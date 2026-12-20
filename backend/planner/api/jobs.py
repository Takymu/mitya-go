"""Фоновые расчёты и поток событий для диспетчера."""

from __future__ import annotations

import json
import logging
from collections import deque
from collections.abc import Callable
from queue import Empty, Full, Queue
from threading import Condition, Event, Lock, Thread
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel

from planner.core import cancel

PROGRESS_INTERVAL_S = 0.25
MAX_ACTIVE_JOBS = 2
MAX_COMPLETED_JOBS = 16
COMPLETED_TTL_S = 900.0
MAX_EVENTS = 64

logger = logging.getLogger(__name__)


def _error_message(error: Exception) -> str:
    if isinstance(error, OSError):
        return "Не удалось прочитать или сохранить данные на диске. Изменение не подтверждено; повторите действие после восстановления хранилища."
    return str(getattr(error, "detail", None) or error)


class PlanningJob:
    def __init__(self) -> None:
        self.events: Queue[tuple[str, dict]] = Queue(maxsize=MAX_EVENTS)
        self._history: deque[tuple[int, str, dict]] = deque(maxlen=MAX_EVENTS)
        self._sequence = 0
        self._condition = Condition()
        self.finished_at: float | None = None
        self.last_progress_at: dict[str | None, float] = {}
        self.stop = Event()

    def progress(self, payload: dict) -> None:
        now = monotonic()
        variant = payload.get("variant")
        last_sent_at = self.last_progress_at.get(variant, float("-inf"))
        if now - last_sent_at < PROGRESS_INTERVAL_S:
            return
        self.last_progress_at[variant] = now
        self._publish("progress", payload)

    def run(self, work: Callable[[Callable[[dict], None]], BaseModel]) -> None:
        cancel.bind(self.stop)
        try:
            result = work(self.progress)
            cancel.check()
            self._publish("done", result.model_dump(mode="json", by_alias=True))
        except cancel.Cancelled:
            logger.info("фоновый расчёт остановлен")
            self._publish("cancelled", {})
        except Exception as exc:
            logger.exception("фоновый расчёт завершился ошибкой")
            self._publish("error", {"detail": _error_message(exc)})
        finally:
            cancel.bind(None)

    def _publish(self, kind: str, payload: dict) -> None:
        with self._condition:
            self._sequence += 1
            self._history.append((self._sequence, kind, payload))
            if kind in {"done", "error", "cancelled"}:
                self.finished_at = monotonic()
            try:
                self.events.put_nowait((kind, payload))
            except Full:
                try:
                    self.events.get_nowait()
                except Empty:
                    pass
                self.events.put_nowait((kind, payload))
            self._condition.notify_all()

    def stream(self):
        cursor = 0
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._sequence > cursor)
                events = [event for event in self._history if event[0] > cursor]
                cursor = self._sequence
            for _, kind, payload in events:
                yield f"event: {kind}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                if kind in {"done", "error", "cancelled"}:
                    return


class JobRegistry:
    def __init__(self) -> None:
        self._jobs: dict[str, PlanningJob] = {}
        self._lock = Lock()

    def submit(self, work: Callable[[Callable[[dict], None]], BaseModel]) -> str:
        job_id = uuid4().hex
        job = PlanningJob()
        with self._lock:
            self._expire()
            if sum(job.finished_at is None for job in self._jobs.values()) >= MAX_ACTIVE_JOBS:
                raise HTTPException(429, "Другие расчёты ещё выполняются. Повторите действие после их завершения.")
            self._jobs[job_id] = job
            try:
                Thread(target=self._run, args=(job, work), daemon=True).start()
            except Exception:
                del self._jobs[job_id]
                raise
        return job_id

    def _run(self, job: PlanningJob, work: Callable[[Callable[[dict], None]], BaseModel]) -> None:
        job.run(work)
        with self._lock:
            self._expire()

    def _expire(self) -> None:
        now = monotonic()
        completed = sorted(
            ((job_id, job) for job_id, job in self._jobs.items() if job.finished_at is not None),
            key=lambda item: item[1].finished_at,
        )
        for index, (job_id, job) in enumerate(completed):
            if now - job.finished_at >= COMPLETED_TTL_S or index < len(completed) - MAX_COMPLETED_JOBS:
                del self._jobs[job_id]

    def cancel(self, job_id: str) -> None:
        self.get(job_id).stop.set()

    def get(self, job_id: str) -> PlanningJob:
        with self._lock:
            self._expire()
            return self._jobs[job_id]


jobs = JobRegistry()
