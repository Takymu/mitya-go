"""Арифметика маршрута и проверка ограничений (DESIGN.md §8).

Единственный источник истины о допустимости плана. Через него проходят
и солвер, и базовый вариант, и ручное переназначение, и объяснения:
времена и метрики всегда пересчитываются здесь, а не берутся из солвера.
Это защищает от расхождения между тем, что показано пользователю,
и тем, что на самом деле посчитал оптимизатор.

Ограничения трёх сортов:

* **совместимость** — подходит ли исполнитель заданию вообще. Это знает
  предметная область: у билайна это квалификация и требуемый транспорт
  (ТЗ §2.2), у другой области будет что-то своё. Ядро спрашивает плагин
  и кэширует ответ (`Geo.rejection`);
* **расходуемые ресурсы** — то, что исполнитель берёт с собой на весь
  день и тратит по маршруту без пополнения. Что именно и сколько — знает
  предметная область (у билайна это оборудование бригады), а нарастающий
  итог по маршруту считает ядро;
* **время** — начало работ попадает в окно, окончание укладывается
  в доступность исполнителя. Это одинаково для любой предметной области,
  и считается здесь.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from planner.core import registry
from planner.core.domain import DomainPlugin
from planner.core.models import (
    Worker,
    Job,
    Route,
    Scenario,
    Stop,
    Violation,
)
from planner.core.timeutil import min_to_hhmm
from planner.core.travel import TravelModel
from planner.core.travel import build as build_travel


class Geo:
    """Индексация точек сценария и доступ к матрицам расстояний.

    В набор точек входят заявки, офис участка и все стартовые точки инженеров,
    отличные от офиса: ТЗ §2.4 предусматривает у инженера собственную точку
    старта, а в данных Юго-Востока есть выездные базы в Домодедове и Кашире.
    Без отдельного узла такой инженер считался бы выезжающим из офиса,
    и расчёт занижал бы его маршрут на десятки километров.
    """

    def __init__(
        self,
        scenario: Scenario,
        travel: TravelModel | None = None,
        domain: DomainPlugin | None = None,
    ) -> None:
        self.scenario = scenario
        self.domain = domain or registry.resolve(scenario)
        missing = [o.id for o in scenario.jobs if not o.has_coords]
        if missing:
            raise ValueError(f"нет координат у заявок: {', '.join(missing[:5])}")
        if not scenario.base.has_coords:
            raise ValueError("нет координат у офиса")

        self.job_ids = [o.id for o in scenario.jobs]
        self.job_index = {job_id: i for i, job_id in enumerate(self.job_ids)}
        points = [o.coords for o in scenario.jobs]

        self.base_index = len(points)
        points.append(scenario.base.coords)

        # Уникальные стартовые точки инженеров сверх офиса.
        self._start_index: dict[str, int] = {}
        extra: dict[tuple[float, float], int] = {scenario.base.coords: self.base_index}
        for worker in scenario.workers:
            if not worker.start.has_coords:
                self._start_index[worker.id] = self.base_index
                continue
            coords = worker.start.coords
            index = extra.get(coords)
            if index is None:
                index = len(points)
                points.append(coords)
                extra[coords] = index
            self._start_index[worker.id] = index

        # build() подключает OSRM, если он задан переменной окружения OSRM_URL
        # и отвечает; иначе возвращает офлайн-модель (DESIGN.md §5).
        self.travel = travel or build_travel(points, self.domain.travel)
        self.jobs = scenario.jobs_by_id
        self.workers = scenario.workers_by_id
        self.consumables = list(self.domain.consumables)
        self._consumable_by_kind = {c.kind: c for c in self.consumables}
        self._rejection: dict[tuple[str, str], Violation | None] = {}
        self._demand: dict[str, dict[str, int]] = {}
        self._capacity: dict[str, dict[str, int]] = {}

    def node(self, job_id: str) -> int:
        return self.job_index[job_id]

    def rejection(self, worker: Worker, job: Job) -> Violation | None:
        """Почему исполнитель не может взять задание; None — может.

        Спрашивает ограничения предметной области по порядку и возвращает
        первое сработавшее: диспетчеру нужна одна понятная причина, а не
        список. Ответ кэшируется — объяснения перебирают вставки заявки
        во все маршруты, и один и тот же вопрос задаётся сотни раз.
        """
        key = (worker.id, job.id)
        if key not in self._rejection:
            self._rejection[key] = self._reject(worker, job)
        return self._rejection[key]

    def _reject(self, worker: Worker, job: Job) -> Violation | None:
        for constraint in self.domain.constraints:
            text = constraint.reject(worker, job)
            if text is not None:
                return Violation(
                    worker_id=worker.id, job_id=job.id, code=constraint.code, text=text
                )
        return None

    def capable(self, job: Job) -> list[Worker]:
        """Кому задание подходит по совместимости — без учёта времени и загрузки."""
        return [w for w in self.scenario.workers if self.rejection(w, job) is None]

    def start_node(self, worker: Worker) -> int:
        """Стартовая точка инженера: его собственная либо офис участка (ТЗ §2.4)."""
        return self._start_index.get(worker.id, self.base_index)

    def leg(self, worker: Worker, from_node: int, to_node: int) -> tuple[float, int]:
        return self.travel.travel(worker.mode, from_node, to_node)

    def demand(self, job_id: str) -> dict[str, int]:
        """Сколько каких ресурсов нужно заданию — только ненулевые."""
        if job_id not in self._demand:
            job = self.jobs[job_id]
            needs = {c.kind: c.demand(job) for c in self.consumables}
            self._demand[job_id] = {kind: n for kind, n in needs.items() if n > 0}
        return self._demand[job_id]

    def capacity(self, worker: Worker) -> dict[str, int]:
        """Что исполнитель взял с собой на весь день — без пополнения.

        Принимает исполнителя, а не идентификатор: оценка «нужно ещё +N»
        примеряет задания на виртуального исполнителя, которого в сценарии нет.
        """
        if worker.id not in self._capacity:
            self._capacity[worker.id] = {c.kind: c.capacity(worker) for c in self.consumables}
        return self._capacity[worker.id]

    def consumable_title(self, kind: str) -> str:
        consumable = self._consumable_by_kind.get(kind)
        return consumable.title if consumable is not None else kind

    def describe_demand(self, needs: dict[str, int]) -> str:
        """«роутер, ТВ-приставка ×2» — для текстов пользователю."""
        return ", ".join(
            self.consumable_title(kind) + (f" ×{count}" if count > 1 else "")
            for kind, count in sorted(needs.items())
        )


@dataclass
class StartState:
    """Откуда и когда инженер готов ехать. При обычном планировании — офис и начало смены.

    `closed` означает, что новых заявок инженер не получит (например, стал
    недоступен), но уже начатые визиты остаются в плане: диспетчер должен
    видеть, что успели сделать до события.
    """

    node: int
    available_min: int
    locked_stops: list[Stop] = field(default_factory=list)
    distance_km: float = 0.0
    travel_min: int = 0
    work_min: int = 0
    wait_min: int = 0
    closed: bool = False


def evaluate_route(
    geo: Geo,
    worker: Worker,
    job_ids: list[str],
    start: StartState | None = None,
    allow_late: bool = False,
) -> tuple[Route, list[Violation]]:
    """Считает времена по порядку посещения и собирает нарушения.

    `allow_late` включается только при перепланировании с разрешённым
    переносом (эксперты, п.2): начало позже обещанного окна перестаёт быть
    нарушением, но фиксируется в `Stop.late_min` — такой визит требует
    звонка клиенту от службы поддержки. Конец смены остаётся жёстким
    в любом случае: за инженера решать нельзя.
    """
    start = start or StartState(node=geo.start_node(worker), available_min=worker.available_from_min)
    violations: list[Violation] = []

    stops: list[Stop] = list(start.locked_stops)
    node = start.node
    clock = start.available_min
    # Расходуемые ресурсы берутся на старте на весь день и не пополняются,
    # поэтому израсходованное считается нарастающим итогом по всему маршруту,
    # включая визиты, выполненные до события.
    stock = geo.capacity(worker)
    used: dict[str, int] = {}
    for locked in start.locked_stops:
        for kind, count in geo.demand(locked.job_id).items():
            used[kind] = used.get(kind, 0) + count
    distance_km = start.distance_km
    travel_min = start.travel_min
    work_min = start.work_min
    wait_min = start.wait_min

    for seq, job_id in enumerate(job_ids, start=len(stops) + 1):
        job = geo.jobs[job_id]
        incompatible = geo.rejection(worker, job)
        if incompatible is not None:
            violations.append(incompatible)

        for kind, count in geo.demand(job_id).items():
            used[kind] = used.get(kind, 0) + count
            if used[kind] > stock.get(kind, 0):
                violations.append(
                    Violation(
                        worker_id=worker.id,
                        job_id=job_id,
                        code="NO_EQUIPMENT",
                        text=(
                            f"не хватает оборудования: "
                            f"«{geo.consumable_title(kind)}» нужен {used[kind]}-й раз, "
                            f"а утром взято {stock.get(kind, 0)}"
                        ),
                    )
                )

        leg_km, leg_min = geo.leg(worker, node, geo.node(job_id))
        arrival = clock + leg_min
        # Приехать раньше окна можно, начать работу — нет (Q&A, блок 5).
        begin = max(arrival, job.window_start_min)
        wait = begin - arrival
        finish = begin + job.service_min

        late = max(0, begin - job.window_end_min)
        if late and not allow_late:
            violations.append(
                Violation(
                    worker_id=worker.id,
                    job_id=job_id,
                    code="WINDOW",
                    text=(
                        f"начало {min_to_hhmm(begin)} позже конца окна "
                        f"{job.window_end} (опоздание {late} мин)"
                    ),
                )
            )
        if finish > worker.available_to_min:
            violations.append(
                Violation(
                    worker_id=worker.id,
                    job_id=job_id,
                    code="SHIFT",
                    text=(
                        f"окончание {min_to_hhmm(finish)} выходит за смену "
                        f"{worker.available_to} (на {finish - worker.available_to_min} мин)"
                    ),
                )
            )

        stops.append(
            Stop(
                job_id=job_id,
                seq=seq,
                travel_km=round(leg_km, 2),
                travel_min=leg_min,
                arrival=min_to_hhmm(arrival),
                wait_min=wait,
                start=min_to_hhmm(begin),
                finish=min_to_hhmm(finish),
                locked=False,
                late_min=late if allow_late else 0,
            )
        )

        distance_km += leg_km
        travel_min += leg_min
        wait_min += wait
        work_min += job.service_min
        node = geo.node(job_id)
        clock = finish

    route = Route(
        worker_id=worker.id,
        stops=stops,
        distance_km=round(distance_km, 2),
        travel_min=travel_min,
        work_min=work_min,
        wait_min=wait_min,
        end_time=min_to_hhmm(clock),
    )
    return route, violations


def evaluate(
    geo: Geo,
    assignment: dict[str, list[str]],
    starts: dict[str, StartState] | None = None,
    allow_late: bool = False,
) -> tuple[list[Route], list[Violation]]:
    """Пересчитывает все маршруты плана и собирает нарушения по всему плану."""
    starts = starts or {}
    routes: list[Route] = []
    violations: list[Violation] = []

    seen: dict[str, str] = {}
    for worker_id, job_ids in assignment.items():
        if worker_id not in geo.workers:
            violations.append(
                Violation(
                    worker_id=worker_id,
                    job_id=None,
                    code="NO_WORKER",
                    text=f"в сценарии нет инженера {worker_id}",
                )
            )
            continue
        worker = geo.workers[worker_id]
        for job_id in job_ids:
            if job_id not in geo.jobs:
                violations.append(
                    Violation(
                        worker_id=worker_id,
                        job_id=job_id,
                        code="NO_JOB",
                        text=f"в сценарии нет заявки {job_id}",
                    )
                )
            elif job_id in seen:
                violations.append(
                    Violation(
                        worker_id=worker_id,
                        job_id=job_id,
                        code="DUPLICATE",
                        text=f"заявка {job_id} назначена дважды: {seen[job_id]} и {worker_id}",
                    )
                )
            else:
                seen[job_id] = worker_id

        known = [o for o in job_ids if o in geo.jobs]
        route, route_violations = evaluate_route(
            geo, worker, known, starts.get(worker_id), allow_late
        )
        routes.append(route)
        violations.extend(route_violations)

    job_by_id = {r.worker_id: r for r in routes}
    routes = [job_by_id[e.id] for e in geo.scenario.workers if e.id in job_by_id]
    return routes, violations


# ------------------------------------------------------------------ вставки


def can_append(
    geo: Geo, worker: Worker, job_ids: list[str], candidate: str, start: StartState | None = None
) -> bool:
    """Помещается ли заявка в конец маршрута — быстрая проверка для базового варианта."""
    _, violations = evaluate_route(geo, worker, [*job_ids, candidate], start)
    return not violations


def best_insertion(
    geo: Geo,
    worker: Worker,
    job_ids: list[str],
    candidate: str,
    start: StartState | None = None,
) -> tuple[int, float] | None:
    """Самая дешёвая допустимая позиция вставки: (индекс, прирост пробега в км).

    Используется объяснениями («на сколько дороже было бы у другого инженера»)
    и ручным переназначением в режиме «вставить в лучшую позицию».
    """
    if geo.rejection(worker, geo.jobs[candidate]) is not None:
        return None
    base, base_violations = evaluate_route(geo, worker, job_ids, start)
    if base_violations:
        return None

    best: tuple[int, float] | None = None
    for position in range(len(job_ids) + 1):
        trial = [*job_ids[:position], candidate, *job_ids[position:]]
        route, violations = evaluate_route(geo, worker, trial, start)
        if violations:
            continue
        delta = round(route.distance_km - base.distance_km, 3)
        if best is None or delta < best[1]:
            best = (position, delta)
    return best


def first_blocking_violation(
    geo: Geo,
    worker: Worker,
    job_ids: list[str],
    candidate: str,
    start: StartState | None = None,
) -> Violation | None:
    """Что именно мешает поставить заявку этому инженеру — для текста причины."""
    incompatible = geo.rejection(worker, geo.jobs[candidate])
    if incompatible is not None:
        return incompatible
    blocking: Violation | None = None
    for position in range(len(job_ids) + 1):
        trial = [*job_ids[:position], candidate, *job_ids[position:]]
        _, violations = evaluate_route(geo, worker, trial, start)
        if not violations:
            return None
        # Мешать может как сама заявка, так и соседняя, которую сдвинула бы вставка;
        # во втором случае это нужно назвать явно, иначе текст вводит в заблуждение.
        own = [v for v in violations if v.job_id == candidate]
        found = own[0] if own else violations[0]
        if not own and found.job_id:
            found = found.model_copy(
                update={"text": f"вставка сдвинула бы заявку {found.job_id}: {found.text}"}
            )
        if blocking is None:
            blocking = found
    return blocking
