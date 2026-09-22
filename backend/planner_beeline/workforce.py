"""Синтетический справочник инженеров (ТЗ §6, DESIGN.md §4.3).

В выгрузке его нет — есть только фамилии бригад в контрольном распределении.
ТЗ разрешает создать такие данные самостоятельно «по тем же правилам»
и описать допущения; правила заданы в data/beeline/config/engineers.yaml.

Генерация детерминирована: одинаковый seed даёт одинаковый справочник.
После генерации проверяются инварианты (см. check_invariants); при нарушении
берётся следующий seed, максимум MAX_ATTEMPTS попыток.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from planner.core.models import (
    Worker,
    Job,
    Point,
    Scenario,
)
from planner_beeline.models import BeelineWorker, Skill, Transport
from planner.core.timeutil import hhmm_to_min
from planner_beeline.paths import CONFIG_DIR

MAX_ATTEMPTS = 100


@dataclass
class Shift:
    start: str
    end: str
    share: float


@dataclass
class RemoteBase:
    """Выездная база: инженеры, начинающие день в удалённом кластере заявок."""

    districts: list[str]
    workers: int


@dataclass
class WorkerConfig:
    count: int
    skills_mix: dict[str, float]
    skill_demand_floor: float
    transport_mix: dict[str, float]
    shifts: list[Shift]
    required_transport_share: float
    min_cars: int
    remote_bases: list[RemoteBase] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


class InvariantError(RuntimeError):
    pass


def load_config(region_id: str, path: Path | None = None) -> WorkerConfig:
    path = path or CONFIG_DIR / "engineers.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    merged: dict[str, Any] = dict(raw.get("defaults") or {})
    merged.update((raw.get("regions") or {}).get(region_id) or {})
    if "count" not in merged:
        raise ValueError(f"в {path} не задан count для региона {region_id!r}")
    return WorkerConfig(
        count=int(merged["count"]),
        skills_mix=dict(merged["skills_mix"]),
        skill_demand_floor=float(merged["skill_demand_floor"]),
        transport_mix=dict(merged["transport_mix"]),
        shifts=[Shift(**s) for s in merged["shifts"]],
        required_transport_share=float(merged["required_transport_share"]),
        min_cars=int(merged["min_cars"]),
        remote_bases=[RemoteBase(**base) for base in merged.get("remote_bases", [])],
    )


def skill_demand(jobs: list[Job], floor: float) -> dict[Skill, float]:
    """Доля навыка в спросе — по рабочим минутам, а не по числу заявок."""
    minutes: dict[Skill, float] = {s: 0.0 for s in Skill}
    for job in jobs:
        minutes[job.skill] += job.service_min
    total = sum(minutes.values()) or 1.0
    shares = {skill: max(value / total, floor) for skill, value in minutes.items()}
    norm = sum(shares.values())
    return {skill: value / norm for skill, value in shares.items()}


def _weighted_choice(rng: random.Random, weights: dict[Any, float]) -> Any:
    keys = sorted(weights, key=str)
    return rng.choices(keys, weights=[weights[k] for k in keys], k=1)[0]


def _pick_skills(rng: random.Random, demand: dict[Skill, float], how_many: int) -> list[Skill]:
    remaining = dict(demand)
    chosen: list[Skill] = []
    for _ in range(how_many):
        if not remaining:
            break
        skill = _weighted_choice(rng, remaining)
        chosen.append(skill)
        remaining.pop(skill)
    return sorted(chosen, key=lambda s: list(Skill).index(s))


def _quota(weights: dict[Any, float], total: int) -> list[Any]:
    """Раздаёт `total` мест по долям методом наибольших остатков.

    На 11–12 инженерах независимая выборка слишком шумит: заданные 30 %
    автомобилистов легко превращаются в 55 %. Квоты дают ровно ту пропорцию,
    которая записана в конфиге, и не зависят от seed.
    """
    keys = sorted(weights, key=str)
    norm = sum(weights[k] for k in keys) or 1.0
    exact = {k: weights[k] / norm * total for k in keys}
    result: list[Any] = []
    counts = {k: int(exact[k]) for k in keys}
    for key in keys:
        result.extend([key] * counts[key])
    remainder = sorted(keys, key=lambda k: (-(exact[k] - counts[k]), str(k)))
    index = 0
    while len(result) < total:
        result.append(remainder[index % len(remainder)])
        index += 1
    return result[:total]


def _shift_plan(config: WorkerConfig) -> list[Shift]:
    """Смены раздаются по долям детерминированно, без обращения к rng."""
    plan: list[Shift] = []
    for shift in config.shifts:
        plan.extend([shift] * round(shift.share * config.count))
    while len(plan) < config.count:
        plan.append(config.shifts[0])
    return plan[: config.count]


def check_invariants(workers: list[Worker], config: WorkerConfig) -> None:
    """Справочник должен позволять проверить все три группы ограничений ТЗ §2.2."""
    for skill in Skill:
        owners = [e for e in workers if skill in e.skills]
        if len(owners) < 2:
            raise InvariantError(f"навык {skill.value}: только {len(owners)} инженеров, нужно ≥2")

    shifts = {(e.available_from, e.available_to) for e in workers}
    if len(shifts) < 2:
        raise InvariantError("обе смены должны быть представлены")
    for shift in shifts:
        covered = {
            skill
            for e in workers
            if (e.available_from, e.available_to) == shift
            for skill in e.skills
        }
        if Skill.EMERGENCY not in covered:
            raise InvariantError(f"в смене {shift[0]}–{shift[1]} некому выполнять аварии")

    transports = {e.mode for e in workers}
    if len(transports) < len(Transport):
        missing = sorted(t.value for t in Transport if t not in transports)
        raise InvariantError(f"не представлен транспорт: {', '.join(missing)}")

    cars = sum(1 for e in workers if e.mode == Transport.CAR)
    if cars < config.min_cars:
        raise InvariantError(f"автомобилистов {cars}, нужно ≥{config.min_cars}")

    # Требуемый транспорт проставляется заявкам «подключение» (см. assign_required_transport),
    # поэтому в каждой смене нужен автомобилист именно с этим навыком — иначе такие
    # заявки невыполнимы в принципе, и ограничение «Ресурс» вырождается в «нет исполнителя».
    for shift in shifts:
        has_car_connection = any(
            e.mode == Transport.CAR
            and Skill.CONNECTION in e.skills
            and (e.available_from, e.available_to) == shift
            for e in workers
        )
        if not has_car_connection:
            raise InvariantError(
                f"в смене {shift[0]}–{shift[1]} нет автомобилиста с навыком подключения"
            )

    if not any(len(e.skills) == 1 for e in workers):
        raise InvariantError("нужен хотя бы один узкий специалист с одним навыком")


def _district_centroid(jobs: list[Job], districts: list[str]) -> Point | None:
    """Центр тяжести заявок кластера — там и базируется выездная бригада."""
    wanted = {name.strip().casefold() for name in districts}
    points = [
        o for o in jobs if o.has_coords and (o.district or "").strip().casefold() in wanted
    ]
    if not points:
        return None
    return Point(
        address=f"выездная база: {', '.join(districts)}",
        lat=sum(o.lat for o in points) / len(points),  # type: ignore[misc]
        lon=sum(o.lon for o in points) / len(points),  # type: ignore[misc]
    )


def _assign_remote_bases(
    workers: list[Worker], config: WorkerConfig, jobs: list[Job]
) -> int:
    """Переносит часть автомобилистов на выездные базы (см. engineers.yaml)."""
    if not config.remote_bases:
        return 0

    candidates = [e for e in workers if e.mode == Transport.CAR]
    moved = 0
    for base in config.remote_bases:
        point = _district_centroid(jobs, base.districts)
        if point is None:
            continue
        for _ in range(base.workers):
            if not candidates:
                break
            worker = candidates.pop(0)
            worker.start = point.model_copy()
            worker.name = f"{worker.name} ({base.districts[0]})"
            moved += 1
    return moved


def _generate_once(
    seed: int, config: WorkerConfig, jobs: list[Job], start: Point
) -> list[Worker]:
    rng = random.Random(seed)
    demand = skill_demand(jobs, config.skill_demand_floor)
    sizes = {"one": 1, "two": 2, "three": 3}
    shifts = _shift_plan(config)

    # Транспорт и число навыков — по квотам (точная пропорция), их порядок
    # перемешивается seed'ом; сами навыки выбираются пропорционально спросу.
    transports = _quota(config.transport_mix, config.count)
    skill_counts = [sizes[k] for k in _quota(config.skills_mix, config.count)]
    rng.shuffle(transports)
    rng.shuffle(skill_counts)

    workers: list[Worker] = []
    for index in range(config.count):
        shift = shifts[index]
        workers.append(
            BeelineWorker(
                id=f"E{index + 1:02d}",
                name=f"Инженер {index + 1:02d}",
                skills=_pick_skills(rng, demand, skill_counts[index]),
                mode=Transport(transports[index]),
                available_from=shift.start,
                available_to=shift.end,
                start=Point(address=start.address, lat=start.lat, lon=start.lon),
            )
        )
    _assign_remote_bases(workers, config, jobs)
    return workers


def generate(
    config: WorkerConfig, seed: int, jobs: list[Job], start: Point
) -> tuple[list[Worker], int]:
    """Возвращает справочник и seed, на котором инварианты сошлись."""
    last: InvariantError | None = None
    for attempt in range(MAX_ATTEMPTS):
        workers = _generate_once(seed + attempt, config, jobs, start)
        try:
            check_invariants(workers, config)
        except InvariantError as exc:
            last = exc
            continue
        return workers, seed + attempt
    raise InvariantError(
        f"за {MAX_ATTEMPTS} попыток не удалось собрать справочник: {last}"
    )


def assign_required_transport(jobs: list[Job], seed: int, share: float) -> int:
    """Проставляет часть заявок «подключение» требование ехать на автомобиле.

    Легенда: инженер везёт клиенту оборудование, пешком его не доставить.
    Без такого поля ограничение «Ресурс» из ТЗ §2.2 нечем проверить.
    """
    candidates = [o for o in jobs if o.skill is Skill.CONNECTION]
    how_many = int(round(len(candidates) * share))
    if how_many <= 0:
        return 0
    rng = random.Random(seed)
    for job in rng.sample(candidates, how_many):
        job.required_transport = Transport.CAR
        job.attributes["required_transport_synthetic"] = True
    return how_many


def populate(
    scenario: Scenario,
    seed: int = 42,
    config_path: Path | None = None,
    region_id: str | None = None,
) -> Scenario:
    """Дополняет сценарий инженерами и требованиями к транспорту (на месте).

    `region_id` нужен, когда сценарий уже переименован (демо-набор), а настройки
    надо взять от региона-основы.
    """
    config = load_config(region_id or scenario.id, config_path)
    workers, used_seed = generate(config, seed, scenario.jobs, scenario.base)
    scenario.workers = workers
    for job in scenario.jobs:
        job.required_transport = None
        job.attributes.pop("required_transport_synthetic", None)
    assign_required_transport(scenario.jobs, used_seed, config.required_transport_share)
    scenario.meta.generator_seed = used_seed
    return scenario


#: Меньше этого числа инварианты не выполнимы: нужны все четыре типа
#: транспорта, аварийщик в каждой смене и хотя бы один узкий специалист.
MIN_WORKERS = 6


def min_count(config: WorkerConfig) -> int:
    """Наименьший состав региона, при котором квоты транспорта сходятся.

    Общего минимума мало: на Юго-Востоке автомобилистов нужно не меньше пяти
    (трое начинают день на выездных базах), а при половине машин в квоте это
    достижимо только с девяти бригад.
    """
    for count in range(MIN_WORKERS, 100):
        quota = _quota(config.transport_mix, count)
        if quota.count(Transport.CAR.value) >= config.min_cars and all(
            transport.value in quota for transport in Transport
        ):
            return count
    raise InvariantError("квоты транспорта не сходятся ни при каком составе")


def resize(
    scenario: Scenario,
    count: int,
    seed: int | None = None,
    config_path: Path | None = None,
    region_id: str | None = None,
) -> Scenario:
    """Пересобирает состав бригад под заданное число (ответ экспертов, п.12).

    Эксперты разрешили определять количество бригад самостоятельно, взяв
    контрольное распределение лишь как ориентир. Состав именно пересобирается,
    а не обрезается: если просто отбросить «лишних», можно остаться без
    аварийщика в вечерней смене или без автомобилиста, и половина заявок
    станет невыполнимой по формальной причине.

    Заявки не трогаются: требование «только на автомобиле» — свойство заявки,
    а не состава, иначе планы с разным числом бригад считались бы на разных
    данных и сравнивать их было бы нельзя.
    """
    base = region_id or scenario.id
    config = load_config(base, config_path)
    minimum = min_count(config)
    if count < minimum:
        reason = (
            f"нужно не меньше {config.min_cars} автомобилистов, часть из них "
            "начинает день на выездных базах"
            if minimum > MIN_WORKERS
            else "при меньшем составе невозможно представить все типы транспорта "
            "и закрыть обе смены"
        )
        raise InvariantError(f"бригад должно быть не меньше {minimum}: {reason}")

    config.count = count
    workers, used_seed = generate(
        config, seed if seed is not None else (scenario.meta.generator_seed or 42),
        scenario.jobs, scenario.base,
    )
    scenario.workers = workers
    scenario.meta.generator_seed = used_seed
    return scenario


def summary(workers: list[Worker]) -> str:
    import collections

    by_transport = collections.Counter(e.mode for e in workers)
    by_size = collections.Counter(len(e.skills) for e in workers)
    by_skill = collections.Counter(s.value for e in workers for s in e.skills)
    by_shift = collections.Counter(f"{e.available_from}–{e.available_to}" for e in workers)
    return (
        f"транспорт {dict(by_transport)}; навыков у инженера {dict(sorted(by_size.items()))}; "
        f"владельцев навыка {dict(by_skill)}; смены {dict(by_shift)}"
    )


def latest_finish(scenario: Scenario) -> int:
    """Самое позднее допустимое окончание работ — для проверки длины смен."""
    return max(o.window_end_min + o.service_min for o in scenario.jobs)


def shift_covers_all_windows(scenario: Scenario) -> bool:
    latest = max(hhmm_to_min(e.available_to) for e in scenario.workers)
    return latest >= max(o.window_end_min for o in scenario.jobs)
