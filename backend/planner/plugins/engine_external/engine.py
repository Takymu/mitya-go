"""Внешний решатель по JSON: экземпляр словаря на вход, ход строками NDJSON, итог Solution."""

from __future__ import annotations

import contextlib
import logging
import os
import shlex
import shutil
import signal
import socket
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException, HTTPResponse, HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from planner.kernel import FROZEN
from planner.kernel.api import Cancel, Progress, View
from planner.kernel.messages import message
from planner.kernel.settings import DEPLOYER_ONLY
from planner.kernel.vocabulary import MAX_SOLUTION_BYTES, Instance, Solution, read_solution, write_instance

PLUGIN = "engine-external"
OWN_CGROUP = Path("/proc/self/cgroup")
CGROUP_ROOT = Path("/sys/fs/cgroup")
CANCEL_POLL_S = 0.1
STDERR_TAIL = 300
OVER_LIMIT_BYTES = MAX_SOLUTION_BYTES + 1
KILL = getattr(signal, "SIGKILL", signal.SIGTERM)

log = logging.getLogger(__name__)
Reader = Callable[[bytes], None]
ReadLine = Callable[[int], bytes]


class Settings(BaseModel):
    """Команда решателя, адрес сервера и необязательные потолки расчёта и пересчёта (только деплойер), потоки."""

    model_config = FROZEN

    command: str = Field(default="vrp", min_length=1, json_schema_extra=DEPLOYER_ONLY)
    url: str = Field(default="", json_schema_extra=DEPLOYER_ONLY)
    threads: int = Field(default=4, ge=1, le=64)
    time_cap_s: int | None = Field(default=None, ge=1, le=600, json_schema_extra=DEPLOYER_ONLY)
    replan_cap_s: int | None = Field(default=None, ge=1, le=600, json_schema_extra=DEPLOYER_ONLY)
    exit_margin_s: float = Field(default=10, ge=0, le=60)

    @field_validator("url")
    @classmethod
    def served(cls, url: str) -> str:
        """Пусто или http(s)://хост[:порт][/путь]; имя, пароль и запрос на сервер не уходят, поэтому запрещены."""
        parts = urlsplit(url)
        plain = parts.scheme in ("http", "https") and parts.hostname and "@" not in parts.netloc and not parts.query
        if url and not (plain and parts.port != 0):
            raise ValueError("адрес движка: http или https с хостом, без имени, пароля и запроса")
        return url


@dataclass(frozen=True)
class ProcessEngine:
    """Решатель подпроцессом: экземпляр файлом --instance, ход в stdout, итог в файл --out, отмена SIGTERM."""

    def solve(self, instance: Instance, progress: Progress, view: View) -> Solution:
        """Итог решателя после read_solution; сбой, таймаут или неверный ответ это ValueError с Message."""
        settings = Settings.model_validate(view.settings)
        if not instance.orders or not instance.routes:
            return Solution(instance_id=instance.id, routes={})
        command = solver_command(settings.command)
        if not found(command):
            raise ValueError(message(PLUGIN, "not-found", command=command))
        budgeted = capped(instance, settings, view.replanning)
        with TemporaryDirectory(prefix="planner-vrp-") as name:
            folder = Path(name)
            source, answer = folder / "instance.json", folder / "answer.json"
            source.write_text(write_instance(budgeted), "utf-8")
            argv = [
                *arguments(command), "solve", "--instance", str(source), "--out", str(answer),
                "--threads", str(min(settings.threads, cpu_limit())), "--progress",
            ]
            budget_s = budgeted.search.time_limit_s
            latest: deque[Solution] = deque(maxlen=1)

            def keep(solution: Solution) -> None:
                latest.append(solution)
                progress(solution)

            run(argv, folder, budget_s, settings.exit_margin_s, view.cancel, reader(instance, keep))
            if not answer.is_file():
                if os.name == "nt" and view.cancel.is_set() and latest:
                    return checked(latest[0])
                raise ValueError(message(PLUGIN, "no-answer"))
            with answer.open("rb") as file:
                return checked(read_solution(file.read(OVER_LIMIT_BYTES), instance))


@dataclass(frozen=True)
class HttpEngine:
    """Решатель сервером: POST <url>/solve, ответ NDJSON chunked или с Content-Length, итог последняя строка."""

    def solve(self, instance: Instance, progress: Progress, view: View) -> Solution:
        """Последняя строка ответа; после отмены лучшая полученная; сбой, таймаут, неверный ответ: ValueError."""
        settings = Settings.model_validate(view.settings)
        if not instance.orders or not instance.routes:
            return Solution(instance_id=instance.id, routes={})
        budgeted = capped(instance, settings, view.replanning)
        latest: deque[Solution] = deque(maxlen=1)

        def keep(solution: Solution) -> None:
            latest.append(solution)
            progress(solution)

        body, budget_s = write_instance(budgeted).encode(), budgeted.search.time_limit_s
        post(settings.url, body, budget_s, settings.exit_margin_s, view.cancel, reader(instance, keep))
        if not latest:
            raise ValueError(message(PLUGIN, "no-answer"))
        return checked(latest[0])


def solver_command(command: str) -> str:
    """Команда решателя: PLANNER_VRP_BIN заменяет умолчание vrp, явная команда деплойера важнее переменной."""
    return shlex.quote(os.environ.get("PLANNER_VRP_BIN") or command) if command == "vrp" else command


def arguments(command: str) -> list[str]:
    """Keep Windows path separators. The executable runs without a shell."""
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    if os.name == "nt":
        lexer.escape = ""
    return list(lexer)


def found(command: str) -> bool:
    """Первое слово команды есть файлом или на PATH."""
    argv = arguments(command)
    return bool(argv) and shutil.which(argv[0]) is not None


def capped(instance: Instance, settings: Settings, replanning: bool) -> Instance:
    """Экземпляр с бюджетом ядра, урезанным потолком деплойера, если он задан; после события свой потолок."""
    cap = settings.replan_cap_s if replanning else settings.time_cap_s
    limit = instance.search.time_limit_s if cap is None else min(instance.search.time_limit_s, cap)
    search = instance.search.model_copy(update={"time_limit_s": limit})
    return instance.model_copy(update={"search": search})


def cpu_limit() -> int:
    """Число процессоров, как его считает решатель: маска ядер и наименьшая квота группы cgroup процесса и предков."""
    quotas = [quota for folder in cgroup_folders() if (quota := cpu_quota(folder)) is not None]
    available = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    return max(1, min([available, *quotas]))


def cgroup_folders() -> list[Path]:
    """Корень cgroup, группа процесса по /proc/self/cgroup и её предки до корня иерархии."""
    try:
        lines = OWN_CGROUP.read_text("utf-8").splitlines()
    except OSError:
        lines = []
    folders = [CGROUP_ROOT]
    for line in lines:
        _, controllers, group = line.split(":", 2)
        parts = Path(group).parts[1:]
        for root in cgroup_roots(controllers):
            folders += [root.joinpath(*parts[:depth]) for depth in range(len(parts) + 1)]
    return folders


def cgroup_roots(controllers: str) -> list[Path]:
    """Корни иерархии строки /proc/self/cgroup: v2 без контроллеров, v1 только с контроллером cpu."""
    if not controllers:
        return [CGROUP_ROOT]
    if "cpu" in controllers.split(","):
        return [CGROUP_ROOT / "cpu", CGROUP_ROOT / "cpu,cpuacct"]
    return []


def cpu_quota(folder: Path) -> int | None:
    """Целые процессоры по квоте папки: v2 cpu.max, v1 cpu.cfs_quota_us и cpu.cfs_period_us; без квоты None."""
    for names in (["cpu.max"], ["cpu.cfs_quota_us", "cpu.cfs_period_us"]):
        try:
            words = " ".join((folder / name).read_text("utf-8") for name in names).split()
            limit, period = int(words[0]), int(words[1])
        except (OSError, ValueError, IndexError):
            continue
        if limit >= 0 and period > 0:
            return limit // period
    return None


def reader(instance: Instance, progress: Progress) -> Reader:
    """Строка хода: JSON Solution через read_solution в progress; строки журнала решателя не JSON и пропускаются."""

    def read(raw: bytes) -> None:
        if raw.lstrip().startswith(b"{"):
            progress(read_solution(raw, instance))

    return read


def feed(readline: ReadLine, read: Reader, stopped: Callable[[], bool]) -> None:
    """Строки в read, не больше предела ответа и байта сверх; строка, оборванная отменой или таймаутом, не ошибка."""
    for raw in iter(lambda: readline(OVER_LIMIT_BYTES), b""):
        try:
            read(raw)
        except ValueError:
            if not stopped():
                raise


def checked(solution: Solution) -> Solution:
    """Итог, если не все потоки поиска упали; частичный сбой потоков идёт в журнал."""
    failed, threads = solution.stats.get("failed_islands", 0), solution.stats.get("threads", 0)
    if isinstance(failed, int) and isinstance(threads, int) and 0 < threads <= failed:
        raise ValueError(message(PLUGIN, "islands"))
    if failed:
        log.warning("внешний движок: аварийно завершилось потоков поиска: %s", failed)
    return solution


def run(argv: list[str], folder: Path, budget_s: int, margin_s: float, cancel: Cancel, read: Reader) -> None:
    """Запуск решателя: строки stdout в read, SIGTERM по отмене, kill после бюджета с запасом; код не 0: ValueError."""
    expired = threading.Event()
    with (
        (folder / "stderr.txt").open("wb") as errors,
        subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=errors, start_new_session=os.name != "nt") as process,
    ):
        watchdog = threading.Timer(budget_s + margin_s, lambda: (expired.set(), signal_group(process, KILL)))
        watchdog.start()
        on_cancel(cancel, lambda: process.poll() is None, lambda: signal_group(process, signal.SIGTERM))
        try:
            feed(process.stdout.readline, read, lambda: cancel.is_set() or expired.is_set())
            code = process.wait()
        finally:
            watchdog.cancel()
            signal_group(process, KILL)
    if expired.is_set():
        raise ValueError(message(PLUGIN, "timeout", seconds=budget_s))
    if code != 0 and not (cancel.is_set() and (code == -signal.SIGTERM or os.name == "nt")):
        log.warning("внешний движок: код возврата %s: %s", code, tail(folder / "stderr.txt"))
        raise ValueError(message(PLUGIN, "exit", code=code))


def tail(path: Path) -> str:
    """Последние STDERR_TAIL байт файла без чтения всего файла."""
    with path.open("rb") as file:
        file.seek(max(0, path.stat().st_size - STDERR_TAIL))
        return file.read().decode("utf-8", errors="replace").strip()


def signal_group(process: subprocess.Popen[bytes], number: int) -> None:
    """Сигнал всей группе решателя: решатель за обёрткой без exec тоже его получает и не держит stdout."""
    with contextlib.suppress(ProcessLookupError):
        if os.name == "nt":
            process.kill()
        else:
            os.killpg(process.pid, number)


def on_cancel(cancel: Cancel, running: Callable[[], bool], stop: Callable[[], object]) -> None:
    """Фоновый поток: зовёт stop, если диспетчер отменил расчёт, пока running."""

    def poll() -> None:
        while running():
            if cancel.is_set():
                stop()
                return
            time.sleep(CANCEL_POLL_S)

    threading.Thread(target=poll, daemon=True).start()


def post(url: str, body: bytes, budget_s: int, margin_s: float, cancel: Cancel, read: Reader) -> None:
    """POST <url>/solve: строки ответа в read; отмена и таймаут действуют и во время connect; отказ: ValueError."""
    if os.name != "nt":
        return _post(url, body, budget_s, margin_s, cancel, read)

    # On Windows shutdown() on another thread need not wake a blocked recv().
    # Keep callbacks on the caller's thread, and never deliver late results.
    from queue import Empty, Full, Queue

    replies = Queue(maxsize=4)
    closed = threading.Event()
    deadline = time.monotonic() + budget_s + margin_s

    def publish(item):
        while not closed.is_set():
            try:
                replies.put(item, timeout=CANCEL_POLL_S)
                return
            except Full:
                continue

    def receive():
        try:
            _post(url, body, budget_s, margin_s, closed, publish)
        except Exception as exc:
            publish(exc)
        finally:
            publish(None)

    threading.Thread(target=receive, daemon=True).start()
    try:
        while not cancel.is_set():
            if time.monotonic() >= deadline:
                raise ValueError(message(PLUGIN, "timeout", seconds=budget_s))
            try:
                value = replies.get(timeout=CANCEL_POLL_S)
            except Empty:
                continue
            if value is None or cancel.is_set():
                return
            if isinstance(value, Exception):
                raise value
            read(value)
    finally:
        closed.set()


def _post(url: str, body: bytes, budget_s: int, margin_s: float, cancel: Cancel, read: Reader) -> None:
    parts = urlsplit(url)
    limit_s = budget_s + margin_s
    connection = (HTTPSConnection if parts.scheme == "https" else HTTPConnection)(
        parts.hostname, parts.port, timeout=limit_s
    )
    expired, done = threading.Event(), threading.Event()
    channel = None
    response = None

    def stopped() -> bool:
        return cancel.is_set() or expired.is_set()

    watchdog = threading.Timer(limit_s, lambda: (expired.set(), shut(channel or connection.sock)))
    watchdog.start()
    on_cancel(cancel, lambda: not done.is_set(), lambda: shut(channel or connection.sock))
    connected = False
    try:
        connected = opened(connection, stopped)
        if connected:
            channel = connection.sock
            connection.request("POST", f"{parts.path.rstrip('/')}/solve", body, {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status != HTTPStatus.OK:
                raise ValueError(message(PLUGIN, "http", status=response.status))
            feed(lambda limit: b"" if stopped() else response.readline(limit), read, stopped)
            if not (stopped() or ended(response)):
                raise ValueError(message(PLUGIN, "cut"))
    except TimeoutError:
        expired.set()
    except (OSError, HTTPException) as error:
        if not stopped():
            raise ValueError(message(PLUGIN, "cut")) from error
    finally:
        done.set()
        watchdog.cancel()
        if response is not None:
            response.close()
        if connected:
            connection.close()
    if expired.is_set():
        raise ValueError(message(PLUGIN, "timeout", seconds=budget_s))


def opened(connection: HTTPConnection, stopped: Callable[[], bool]) -> bool:
    """connect в фоновом потоке: отмена и таймаут его не ждут, брошенное соединение поток закрывает сам."""
    finished, failure = threading.Event(), []

    def connect() -> None:
        try:
            connection.connect()
        except OSError as error:
            failure.append(error)
        if stopped():
            connection.close()
        finished.set()

    threading.Thread(target=connect, daemon=True).start()
    while not finished.wait(CANCEL_POLL_S):
        if stopped():
            return False
    if stopped():
        connection.close()
        return False
    if failure:
        raise ValueError(message(PLUGIN, "unreachable")) from failure[0]
    return True


def ended(response: HTTPResponse) -> bool:
    """Конец тела по разметке HTTP: последний кусок chunked или вся Content-Length; без разметки конца нет."""
    return response.chunk_left is None if response.chunked else response.length == 0


def shut(channel: socket.socket | None) -> None:
    """Закрывает сокет в обе стороны: сервер видит отмену, чтение ответа заканчивается; до connect сокета нет."""
    if channel is not None:
        with contextlib.suppress(OSError):
            channel.shutdown(socket.SHUT_RDWR)
