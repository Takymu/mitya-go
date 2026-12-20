"""Смена МитяGo. Вставки в план проверяет тот же валидатор, что и движки ЛЦТ."""
import time
from collections import Counter
from dataclasses import dataclass

from planner.kernel.api import Nodes
from planner.kernel.records import DayState, EngineerState, Point, Route, Visit
from planner.kernel.runtime.validator import evaluate, route_evaluator
from planner.kernel.vocabulary import Instance, OrderSpec, RouteSpec, Search, Window

from .models import Day, Job, Worker, minute, clock
from .roads import endpoint, table


def blocked(day: Day, job: Job, worker: Worker) -> str:
    if worker.absent:
        return "Не на смене"
    if job.skill.casefold() not in {s.casefold() for s in worker.skills}:
        return "Нет навыка"
    if job.permit:
        expires = worker.permits.get(job.permit)
        if not expires:
            return "Нет допуска"
        if expires < day.day:
            return "Допуск истёк"
    return ""


@dataclass
class Option:
    worker: str
    visit: Visit
    sequence: list[str]
    score: float
    near_home: bool

    def summary(self):
        return dict(worker=self.worker, km=round(self.visit.travel_m / 1000, 1),
                    minutes=self.visit.travel_min, arrival=clock(self.visit.start),
                    finish=clock(self.visit.finish), home=self.near_home)


class Planner:
    def __init__(self, day: Day):
        self.started_at = time.time()
        self.day = day
        points = tuple(Point(p.lat, p.lon, p.address) for p in [*day.workers.values(), *day.jobs.values()])
        starts = {key: i for i, key in enumerate(day.workers)}
        orders = {key: i for i, key in enumerate(day.jobs, len(starts))}
        coords = tuple((p.lat, p.lon) for p in points)
        self.tables = {w.mode: table(w.mode, coords, endpoint(w.mode)) for w in day.workers.values()}
        self.nodes = Nodes(points, orders, starts, {mode: t.matrix for mode, t in self.tables.items()})
        self.now = day.now()
        self.routes = {wid: list(day.routes.get(wid, ())) for wid in starts}
        # Закрытые выезды не повторяются при каждом сдвиге часов. Последний адрес
        # становится началом оставшегося пути, в отчёте сохраняются пройденные плечи.
        completed = {}
        remaining_starts = starts.copy()
        # Minutes can tie (always in a simulated shift). The append-only log
        # records the order of the completion commands, including Telegram.
        completed_at = {e.job: i for i, e in enumerate(day.log) if e.action == "done"}
        for wid, ids in self.routes.items():
            done = sorted((j for j in day.jobs.values() if j.owner == wid and j.status == "done"),
                          key=lambda j: (completed_at.get(j.id, -1), j.finished or 0))
            if not done:
                continue
            matrix = self.nodes.travel[day.workers[wid].mode]
            start = starts[wid]
            visits = []
            for job in done:
                dest = orders[job.id]
                minutes = matrix.time_min[start][dest]
                metres = matrix.distance_m[start][dest]
                arrival = job.finished - job.duration
                visits.append(Visit(job.id, arrival - minutes, arrival, arrival, job.finished,
                                    minutes, metres, True, True))
                start = dest
            completed[wid] = EngineerState(
                wid, self.now, done=tuple(visits),
                load_min=sum(v.finish - v.depart for v in visits),
                distance_m=sum(v.travel_m for v in visits),
            )
            remaining_starts[wid] = start
            self.routes[wid] = [j.id for j in done] + [i for i in ids if day.jobs[i].status != "done"]
        self.reasons = {(j.id, w.id): blocked(day, j, w) for j in day.jobs.values() for w in day.workers.values()}
        self.instance = Instance(
            id="mityago", travel=dict(self.nodes.travel), search=Search(time_limit_s=2, no_improve_s=1, seed=1),
            orders=tuple(OrderSpec(
                id=j.id, node=orders[j.id], service_min=j.duration, demand={"jobs": 1},
                window=Window(start=minute(j.start), end=max(0, minute(j.end) - j.duration)),
                allowed=tuple(w for w in starts if not self.reasons[j.id, w] or j.owner == w),
            ) for j in day.jobs.values()),
            routes=tuple(RouteSpec(id=w.id, mode=w.mode, start_node=remaining_starts[w.id],
                                   capacity={"jobs": w.limit - (len(completed[w.id].done) if w.id in completed else 0)},
                                   window=Window(start=minute(w.start), end=minute(w.end)))
                         for w in day.workers.values()),
        )
        self.state = DayState(day.day.isoformat(), self.now, day.revision, tuple(orders), completed, self.now * 60)
        self.check = route_evaluator(self.instance, self.nodes, self.state)
        self.cache: dict[tuple[str, tuple], Route] = {}

    def route(self, wid, seq):
        key = wid, tuple(seq)
        if key not in self.cache:
            self.cache[key] = self.check(wid, seq)[0]
        return self.cache[key]

    def options(self, job: Job, preferred: str = "", *, refused: dict[str, str] | None = None):
        """Цена добавленной дороги, нагрузки, срочности и последнего плеча домой."""
        choices = []
        rejected = Counter()
        earliest = None
        for wid, w in self.day.workers.items():
            if preferred and preferred != wid:
                continue
            seq = [i for i in self.routes[wid] if i != job.id]
            issue = self.reasons[job.id, wid]
            if issue or len(seq) >= w.limit:
                rejected[issue or "Достигнут лимит"] += 1
                if refused is not None:
                    refused[wid] = issue or "Достигнут лимит смены"
                continue
            existing = self.route(wid, seq)
            frozen = max((i + 1 for i, key in enumerate(seq)
                          if self.day.jobs[key].status in ("accepted", "done")), default=0)
            best = None
            for pos in range(frozen, len(seq) + 1):
                order = seq[:pos] + [job.id] + seq[pos:]
                route, violations = self.check(wid, order)
                visit = route.visits[pos]
                if violations:
                    if visit.finish > minute(job.end) and visit.finish <= minute(w.end):
                        earliest = min(earliest or visit.finish, visit.finish)
                    continue
                home_min = self.nodes.travel[w.mode].time_min[self.nodes.order_node[job.id]][self.nodes.start_node[wid]]
                last = self.day.home_rule and pos == len(seq) and minute(job.end) >= minute(w.end) - 120
                score = (route.travel_min - existing.travel_min + 18 * len(seq) / w.limit
                         + (visit.start - self.now) * (1 if job.urgent else 0.02)
                         + (home_min * 0.45 if last else 0))
                option = Option(wid, visit, order, score, last and home_min <= 20)
                if best is None or option.score < best.score:
                    best = option
            if best:
                choices.append(best)
            else:
                rejected["Не успевает в окно или до конца смены"] += 1
                if refused is not None:
                    refused[wid] = "Не успевает в окно или до конца смены"
        choices.sort(key=lambda c: (c.score, c.visit.start, c.worker))
        reason = " · ".join(f"{key} ({count})" for key, count in rejected.most_common())
        if not choices and earliest:
            reason += f". Ближайшее окончание работы около {clock(earliest)}, уточните окно"
        return choices, reason

    def rebuild(self, stable=True):
        """Сохраняем подтверждённые назначения. Срочные вставляем до обычных."""
        day = self.day
        if day.started is None:
            day.started = self.started_at
        for state in self.state.engineers.values():
            for visit in state.done:
                job = day.jobs[visit.order_id]
                job.travel_min, job.travel_m = visit.travel_min, visit.travel_m
        for wid, seq in self.routes.items():
            self.routes[wid] = [i for i in seq if i in day.jobs and day.jobs[i].owner == wid]
        old = day.proposals
        day.proposals = {}
        waiting = sorted((j for j in day.jobs.values() if j.status == "open"),
                         key=lambda j: (not j.urgent, j.end, j.start, j.id))
        for job in waiting:
            prior = old.get(job.id, "") if stable and not job.urgent else ""
            candidates, _ = self.options(job, prior)
            if prior and not candidates:
                candidates, _ = self.options(job)
            if candidates:
                choice = candidates[0]
                self.routes[choice.worker] = choice.sequence
                day.proposals[job.id] = choice.worker
        day.routes = self.routes

    def select(self, job: Job, wid: str):
        origin = job.owner or self.day.proposals.get(job.id)
        if job.status not in ("open", "assigned") or not origin or job.id not in self.routes[origin]:
            raise ValueError("Можно передать только запланированную заявку до принятия мастером")
        if origin == wid:
            raise ValueError("Заявка уже у этого мастера")
        refused = {}
        options, _ = self.options(job, preferred=wid, refused=refused)
        selected = next((c for c in options if c.worker == wid), None)
        if not selected:
            raise ValueError(refused.get(wid, "Такое назначение сейчас невозможно. Пересчитайте план"))
        remaining = [key for key in self.routes[origin] if key != job.id]
        if self.check(origin, remaining)[1]:
            raise ValueError("После передачи нарушается расписание исходного мастера")
        self.routes[origin] = remaining
        self.routes[wid] = selected.sequence
        self.day.routes = self.routes
        self.day.proposals.pop(job.id, None)

    def geometry(self):
        """One directed leg per visit in the order validated by the solver."""
        result = {}
        for wid, ids in self.routes.items():
            legs = []
            road = self.tables[self.day.workers[wid].mode]
            start = self.nodes.start_node[wid]
            for key in ids:
                dest = self.nodes.order_node[key]
                legs.append(dict(job=key, **road.leg(start, dest)))
                start = dest
            result[wid] = legs
        return result

    def evaluate(self):
        return evaluate(self.routes, self.instance, self.nodes, self.state)

    def schedule(self, result):
        """Ready time, travel, visits and free intervals on the same clock as the validator.

        For an early arrival, the worker can depart later and still meet the
        window. Display that margin *before* travel so it isn't counted twice.
        """
        schedule = {}
        for wid, route in result.routes.items():
            worker = self.day.workers[wid]
            cursor = max(minute(worker.start), self.now)
            end = minute(worker.end)
            slots, free, closed = [], [], []
            for visit in route.visits:
                job = self.day.jobs[visit.order_id]
                if job.status == "done":
                    closed.append(job.id)
                    continue
                depart = visit.start - visit.travel_min
                if cursor < depart and not worker.absent:
                    free.append([cursor, min(depart, end)])
                slots.append(dict(job=job.id, depart=depart, start=visit.start, finish=visit.finish,
                                  minutes=visit.travel_min, metres=visit.travel_m,
                                  late=visit.finish > min(minute(job.end), end)))
                cursor = visit.finish
            if cursor < end and not worker.absent:
                free.append([cursor, end])
            schedule[wid] = dict(slots=slots, free=[(a,b) for a,b in free if b > a], closed=closed,
                                 travel=route.travel_min, work=route.work_min)
        return schedule

    def history(self):
        if not self.day.jobs or any(j.actual not in self.routes for j in self.day.jobs.values()):
            return None
        original = {wid: [j.id for j in self.day.jobs.values() if j.actual == wid] for wid in self.routes}
        total = 0
        for wid, seq in original.items():
            times = self.nodes.travel[self.day.workers[wid].mode].time_min
            node = self.nodes.start_node[wid]
            for key in seq:
                dest = self.nodes.order_node[key]
                total += times[node][dest]
                node = dest
        return total
