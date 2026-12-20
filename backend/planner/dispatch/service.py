"""Команды рабочего дня. Интерфейс и Telegram проходят одни и те же переходы."""
from __future__ import annotations

import os
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from planner.paths import RUNTIME_DIR
from .imports import example, parse
from .models import NOVOSIBIRSK, ROUTING_VERSION, Day, Job, Request, Transfer, Worker, minute
from .planning import Planner


class Conflict(ValueError):
    pass


def demo() -> Day:
    day = Day(day=datetime.now(NOVOSIBIRSK).date(), demo=True,
              workers=parse("masters.csv", example("masters", "csv"), True),
              jobs=parse("orders.csv", example("orders", "csv"), False))
    Planner(day).rebuild()
    day.record("demo", "Загружена демонстрационная смена")
    return day


class Store:
    def __init__(self, path: Path = RUNTIME_DIR / "dispatch.sqlite3"):
        self.path = path

    def apply(self, change=None, revision=None):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS shifts (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM shifts ORDER BY id DESC LIMIT 1").fetchone()
            day = Day.model_validate_json(row[0]) if row else demo()
            upgrade = row and ("routing_version" not in day.model_fields_set or day.routing_version < ROUTING_VERSION)
            if upgrade:
                day.routing_version = ROUTING_VERSION
            if upgrade and day.demo and len(day.log) == 1 and day.log[0].action == "demo":
                # Only replace an untouched bundled example, never an import.
                new_day = demo()
                new_day.revision = day.revision + 1
                day = new_day
            elif upgrade and day.routes:
                Planner(day).rebuild(stable=False)
                day.revision += 1
                day.record("plan", "Маршруты пересчитаны по дорогам")
            if revision is not None and revision != day.revision:
                raise Conflict("Смена уже изменилась. Данные обновлены, проверьте назначение")
            if change is not None:
                replacement = change(day)
                if replacement is not None:
                    replacement.revision = day.revision
                    day = replacement
                day.revision += 1
            if row is None or change is not None or upgrade:
                db.execute("INSERT INTO shifts(payload) VALUES (?)", (day.model_dump_json(),))
            return day


def mark(day: Day, job: Job, worker: str, action: str, reason="", source="desk"):
    if not worker or worker != job.owner:
        raise Conflict("Заявка больше не назначена этому мастеру")
    if action == "accept" and job.status == "assigned":
        job.status = "accepted"
        label = "Принял заявку"
    elif action == "done" and job.status == "accepted":
        job.status = "done"
        job.finished = day.now()
        label = "Выполнил заявку"
    elif action == "fail" and job.status in ("assigned", "accepted") and reason.strip():
        job.status, job.owner, job.reason = "deferred", "", reason.strip()
        job.ticket = job.delivery = ""
        label = "Не получилось"
    else:
        raise ValueError("Недопустимый статус или не указана причина")
    day.record(action, label, job=job.id, worker=worker, reason=reason, source=source)
    if action in ("done", "fail"):
        Planner(day).rebuild()


def assign(day: Day, job: Job, wid: str, reason: str):
    recommended = job.owner or day.proposals.get(job.id)
    if job.status not in ("open", "assigned") or not recommended:
        raise Conflict("Заявка уже принята, закрыта или недоступна для передачи")
    if wid not in day.workers:
        raise ValueError("Мастер не найден")
    manual = recommended != wid
    if not manual and job.owner:
        raise Conflict("Заявка уже у этого мастера")
    if manual and not reason.strip():
        raise ValueError("Укажите причину замены")
    planner = Planner(day)
    if manual:
        change = Transfer(job=job.id, origin=recommended, target=wid, assigned=bool(job.owner),
                          routes={k: list(planner.routes[k]) for k in (recommended, wid)}, elapsed=day.elapsed)
        planner.select(job, wid)
        day.transfer = change
    else:
        if planner.check(wid, day.routes[wid])[1]:
            raise Conflict("Окно изменилось. Пересчитайте план")
        day.proposals.pop(job.id)
    confirm(day, job, wid, manual, reason)


def dispatch(day: Day, job: Job, wid: str):
    """Issue a fresh assignment. Old bot callbacks must stop working."""
    job.status, job.owner = "assigned", wid
    job.assigned = time.time()
    job.ticket = secrets.token_hex(8)
    job.delivery = "queued" if not day.demo and os.getenv("MITYA_BOT_TOKEN") else "local"


def confirm(day: Day, job: Job, wid: str, manual=False, reason=""):
    dispatch(day, job, wid)
    if day.started is not None:
        day.elapsed = round(job.assigned - day.started)
    label = f"Передача от мастера {day.workers[day.transfer.origin].name}" if manual else "Подтверждено"
    day.record("replace" if manual else "assign", label,
               job=job.id, worker=wid, reason=reason.strip())


def last_transfer(day: Day):
    change = day.transfer
    if not change or not day.log or day.log[-1].action != "replace":
        return None
    job = day.jobs.get(change.job)
    if job and job.status == "assigned" and job.owner == change.target:
        return change
    return None


def undo_transfer(day: Day):
    change = last_transfer(day)
    if not change:
        raise Conflict("Смена уже изменилась. Отменить передачу нельзя")
    planner = Planner(day)
    if any(planner.check(wid, seq)[1] for wid, seq in change.routes.items()):
        raise Conflict("Вернуть прежнее расписание уже нельзя. Проверьте сроки")
    job = day.jobs[change.job]
    day.routes.update(change.routes)
    if change.assigned:
        dispatch(day, job, change.origin)
    else:
        job.status, job.owner, job.assigned = "open", "", None
        job.ticket = job.delivery = ""
        day.proposals[job.id] = change.origin
    day.transfer, day.elapsed = None, change.elapsed
    day.record("undo", "Перенос отменён", job=job.id, worker=change.origin)


def command(day: Day, action: str, key="", worker="", reason="", data=None):
    if action == "demo":
        return demo()
    if action == "undo":
        undo_transfer(day)
    elif action == "plan":
        Planner(day).rebuild(stable=False)
        day.record("plan", "Пересчитан план смены")
    elif action == "home":
        day.home_rule = not day.home_rule
        Planner(day).rebuild(stable=False)
        day.record("home", "Изменено правило последнего выезда")
    elif action == "confirm":
        planner = Planner(day)
        if not day.proposals or planner.evaluate().violations:
            raise Conflict("Проверьте сроки и пересчитайте план")
        for jid, wid in day.proposals.items():
            confirm(day, day.jobs[jid], wid)
        day.proposals.clear()
    elif action == "worker":
        person = Worker.model_validate(data)
        if person.id not in day.workers and len(day.workers) >= 100:
            raise ValueError("Максимум 100 мастеров за смену")
        if any(j.owner == person.id for j in day.jobs.values()):
            raise ValueError("Сначала освободите мастера от назначений")
        day.workers[person.id] = person
        Planner(day).rebuild()
        day.record("worker", "Сохранён профиль", worker=person.id)
    elif action == "absence" and worker in day.workers:
        person = day.workers[worker]
        person.absent = not person.absent
        day.record("absence", "Не вышел на смену" if person.absent else "Вернулся на смену", worker=worker)
        if person.absent:
            for job in day.jobs.values():
                if job.owner == worker and job.status == "assigned":
                    job.owner = job.ticket = job.delivery = ""
                    job.status, job.assigned = "open", None
                    day.record("release", "Возвращена на подбор", worker=worker, job=job.id)
        Planner(day).rebuild()
    elif action == "new":
        request = Request.model_validate(data)
        if request.id in day.jobs or len(day.jobs) >= 300:
            raise ValueError("Номер уже занят или достигнут лимит в 300 заявок")
        day.jobs[request.id] = Job(**request.model_dump())
        Planner(day).rebuild()
        day.record("new", "Срочная заявка" if request.urgent else "Новая заявка", job=request.id)
    elif key in day.jobs:
        job = day.jobs[key]
        if action == "assign":
            assign(day, job, worker, reason)
        elif action == "retry" and job.status == "deferred":
            job.status, job.assigned = "open", None
            Planner(day).rebuild()
            day.record("retry", "Снова в очереди", job=key)
        else:
            mark(day, job, worker, action, reason)
    else:
        raise ValueError("Проверьте номер заявки или мастера")


def view(day: Day):
    planner = Planner(day)
    result = planner.evaluate()
    visits = {v.order_id: v for r in result.routes.values() for v in r.visits}
    travel = sum(r.travel_min for r in result.routes.values())
    work = sum(r.work_min for r in result.routes.values())
    assignments = [e for i, e in enumerate(day.log) if e.action in ("assign", "replace")
                   and not (i+1 < len(day.log) and day.log[i+1].action == "undo")]
    jobs = []
    late = 0
    for j in day.jobs.values():
        visit = visits.get(j.id)
        end = minute(j.end)
        overdue = (j.finished if j.finished is not None else planner.now) > end
        late += int(overdue)
        warning = j.status != "done" and (not visit or visit.finish + 15 > end)
        reminder = j.status == "assigned" and j.assigned is not None and time.time() - j.assigned >= 900
        jobs.append(dict(**j.model_dump(exclude={"ticket"}), proposed=day.proposals.get(j.id),
                         minutes=visit.travel_min if visit else None, risk=warning, overdue=overdue,
                         reminder=reminder))
    report = dict(travel=travel, historical=planner.history() if len(visits) == len(jobs) else None,
                  road_share=round(100 * travel / max(1, travel + work)),
                  work=work, late=late, assignments=len(assignments),
                  unchanged=sum(e.action == "assign" for e in assignments),
                  finished=sum(j.status == "done" for j in day.jobs.values()),
                  elapsed=day.elapsed)
    return dict(day=day.day, demo=day.demo, revision=day.revision, jobs=jobs, workers=list(day.workers.values()),
                schedule=planner.schedule(result), undo=last_transfer(day).job if last_transfer(day) else None,
                routes=planner.routes if day.routes else {}, geometry=planner.geometry(), home_rule=day.home_rule, now=planner.now, report=report,
                log=list(reversed(day.log)), invalid=bool(result.violations))
