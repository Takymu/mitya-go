"""kernel.field: отметки GPS и последний факт статуса по инженерам дня."""

from __future__ import annotations

from collections.abc import Iterable

from planner.kernel import KERNEL
from planner.kernel.changes import Actor
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, PositionFact, StatusFact
from planner.kernel.runtime import day
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.store import Records
from planner.kernel.runtime.view import Runtime
from planner.kernel.views import FieldArgs, FieldEngineer, FieldMark, FieldStatus, FieldView


def read(runtime: Runtime, actor: Actor, args: FieldArgs) -> FieldView | Rejected:
    """Отметки после since_s, последний факт статуса и секунда последней отметки по инженерам; day.missing."""
    with day.QUEUE:
        return _view(runtime.store.records(args.day_id), args)


def _view(records: Records, args: FieldArgs) -> FieldView | Rejected:
    """Вид фактов дня по инженерам записей дня и авторам отметок или статусов."""
    if records.get(Day, args.day_id) is None:
        return Rejected(reasons=(message(KERNEL, "day.missing", day=args.day_id),))
    marks = _marks(records.all(PositionFact), args)
    statuses = _statuses(records.all(StatusFact))
    known = {engineer.id for engineer in records.all(Engineer)} | set(marks) | set(statuses)
    return FieldView(engineers={engineer_id: _engineer(engineer_id, marks, statuses, args) for engineer_id in sorted(known)})


def _marks(facts: Iterable[PositionFact], args: FieldArgs) -> dict[str, list[PositionFact]]:
    """Отметки по инженерам в порядке времени, после since_s, не больше limit_per_engineer."""
    grouped: dict[str, list[PositionFact]] = {}
    kept = (fact for fact in facts if args.since_s is None or fact.at_s > args.since_s)
    for fact in sorted(kept, key=lambda fact: (fact.engineer_id, fact.at_s, fact.carrier)):
        grouped.setdefault(fact.engineer_id, []).append(fact)
    return {engineer_id: found[: args.limit_per_engineer] for engineer_id, found in grouped.items()}


def _statuses(facts: Iterable[StatusFact]) -> dict[str, StatusFact]:
    """Последний по времени факт статуса каждого инженера."""
    latest: dict[str, StatusFact] = {}
    for fact in sorted(facts, key=lambda fact: fact.at_s):
        latest[fact.engineer_id] = fact
    return latest


def _engineer(
    engineer_id: str,
    marks: dict[str, list[PositionFact]],
    statuses: dict[str, StatusFact],
    args: FieldArgs,
) -> FieldEngineer:
    """Инженер с отметками, последним статусом и секундой последней отметки."""
    own = [_mark(fact) for fact in marks.get(engineer_id, [])]
    latest = statuses.get(engineer_id)
    return FieldEngineer(
        engineer_id=engineer_id,
        marks=tuple(own),
        status=FieldStatus(status=latest.status, order_id=latest.order_id, t_s=latest.at_s) if latest else None,
        last_mark_s=own[-1].t_s if own else None,
    )


def _mark(fact: PositionFact) -> FieldMark:
    """Отметка вида: координаты, точность и скорость из факта, если поле есть."""
    return FieldMark(
        t_s=fact.at_s,
        lat=fact.point.lat,
        lon=fact.point.lon,
        accuracy_m=fact.accuracy_m,
        speed_kmh=fact.speed_kmh,
    )
