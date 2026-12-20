"""Именованные снимки дня с планами, слоями, расписаниями и историей под новыми ID."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from pydantic import TypeAdapter

from planner.kernel import KERNEL
from planner.kernel.changes import Actor, Block, Change, Committed, Delete, Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.messages import message
from planner.kernel.records import RECORD_KINDS, Day, Plan
from planner.kernel.runtime.view import Runtime, RuntimeView

SAVES = "saved_plans"
SAVE = f"{KERNEL}.save"
LOAD = f"{KERNEL}.load"
RENAME = f"{KERNEL}.rename"
DELETE = f"{KERNEL}.delete"
ACTOR = Actor(kind="kernel", id=KERNEL)


def rename(runtime: Runtime, view: RuntimeView, args: Mapping[str, Any]) -> Committed | Block:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        return Block(message(KERNEL, "request.invalid", fields=("args.name",)))
    if view.plan is None:
        return Block(message(KERNEL, "request.invalid", fields=("plan_id",)))
    plan = replace(view.plan, name=name.strip(), version=view.plan.version + 1)
    entry = runtime.store.apply(plan.day_id, view.actor, RENAME, (Put(plan),), view.now)
    evaluation = runtime.store.cached(plan.id, view.plan.version)
    if evaluation is not None:
        runtime.store.cache(plan.id, plan.version, evaluation)
    return Committed(seq=entry.seq, day_id=plan.day_id, plan_id=plan.id, version=plan.version, result={"name": plan.name})


def delete(runtime: Runtime, view: RuntimeView) -> Committed | Block:
    plan = view.plan
    if plan is None:
        return Block(message(KERNEL, "request.invalid", fields=("plan_id",)))
    if plan.origin == "baseline" or (plan.origin != "manual" and plan.engine.startswith("engine-baseline@")):
        return Block(message(KERNEL, "plan.delete-baseline"))
    if plan.status == "selected":
        return Block(message(KERNEL, "plan.delete-selected"))
    plans = runtime.store.records(plan.day_id).all(Plan)
    if any(item.parent_id == plan.id for item in plans):
        return Block(message(KERNEL, "plan.delete-parent"))
    entry = runtime.store.apply(plan.day_id, view.actor, DELETE, (Delete(Plan, plan.id),), view.now)
    return Committed(seq=entry.seq, day_id=plan.day_id, result={"deleted": plan.id})


def save(runtime: Runtime, view: RuntimeView, args: Mapping[str, Any]) -> Committed | Block:
    """Записать независимый JSON-снимок в поля дня, не меняя версию выбранного плана."""
    name = args.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        return Block(message(KERNEL, "request.invalid", fields=("args.name",)))
    if view.plan is None:
        return Block(message(KERNEL, "request.invalid", fields=("plan_id",)))
    day = runtime.store.records(view.day.day_id).get(Day, view.day.day_id)
    kinds = _kinds(runtime)
    snapshot = _snapshot(runtime, day.id, view.plan.id, kinds)
    saved_id = uuid.uuid4().hex
    saved = {"name": name.strip(), **snapshot}
    fields = {**day.fields, SAVES: {**day.fields.get(SAVES, {}), saved_id: saved}}

    entry = runtime.store.apply(day.id, ACTOR, SAVE, (Put(replace(day, fields=fields)),), view.now)

    return Committed(
        seq=entry.seq,
        day_id=day.id,
        plan_id=view.plan.id,
        version=view.plan.version,
        result={"saved_id": saved_id, "name": saved["name"]},
    )


def load(runtime: Runtime, view: RuntimeView, args: Mapping[str, Any]) -> Committed | Block:
    """Восстановить снимок отдельным днём через публичный журнал хранилища, не перезаписывая global."""
    saved_id = args.get("saved_id")
    if not isinstance(saved_id, str) or not saved_id:
        return Block(message(KERNEL, "request.invalid", fields=("args.saved_id",)))
    day = runtime.store.records(view.day.day_id).get(Day, view.day.day_id)
    snapshot = day.fields.get(SAVES, {}).get(saved_id)
    if snapshot is None:
        return Block(message(KERNEL, "saved.missing", saved=saved_id))
    kinds = _kinds(runtime)
    day_id = uuid.uuid4().hex
    plans = _plans(snapshot["journal"])
    ids = {
        key: uuid.uuid4().hex
        for plan in plans
        for key in (plan["id"], plan.get("parent_id"), plan.get("group_id"))
        if key is not None
    }
    entries = [(item, _decode_changes(item["changes"], kinds, day_id, ids)) for item in snapshot["journal"]]
    layers = {
        ids[plan_id]: _decode_changes(changes, kinds, day_id, ids)
        for plan_id, changes in snapshot.get("layers", {}).items()
    }
    schedules = [
        (
            ids[item["plan"]],
            item["version"],
            TypeAdapter(Evaluation).validate_python(item["evaluation"]),
        )
        for item in snapshot.get("schedules", ())
    ]

    for item, changes in entries:
        runtime.store.apply(
            day_id,
            Actor(**item["actor"]),
            item["action"],
            changes,
            item["at"],
            cause=item.get("cause"),
            reverts=item.get("reverts"),
            layers={
                ids[plan_id]: _decode_changes(layer, kinds, day_id, ids)
                for plan_id, layer in item.get("layers", {}).items()
            },
        )
    for plan_id, changes in layers.items():
        runtime.store.set_layer(plan_id, changes)
    for plan_id, version, evaluation in schedules:
        runtime.store.cache(plan_id, version, evaluation)
    plan_id = ids[snapshot["plan_id"]]
    plan = runtime.store.records(day_id).get(Plan, plan_id)
    entry = runtime.store.apply(day_id, ACTOR, LOAD, (), view.now)

    return Committed(
        seq=entry.seq,
        day_id=day_id,
        plan_id=plan_id,
        version=plan.version,
        result={"saved_id": saved_id, "name": snapshot["name"]},
    )


def _kinds(runtime: Runtime) -> dict[str, type]:
    own = runtime.registry(runtime.deployer.plugins).record_types()
    return {
        **RECORD_KINDS,
        **{kind.kind: kind.cls for kind in own if kind.scope == "day"},
    }


def _snapshot(runtime: Runtime, day_id: str, plan_id: str, kinds: Mapping[str, type]) -> dict[str, Any]:
    entries = runtime.store.journal(day_id)
    journal = [
        {
            "actor": TypeAdapter(Actor).dump_python(entry.actor, mode="json"),
            "action": entry.action,
            "at": entry.at,
            "cause": entry.cause,
            "reverts": entry.reverts,
            "changes": _encode_changes(entry.changes, kinds),
            "layers": {plan_id: _encode_changes(layer, kinds) for plan_id, layer in entry.layers.items()},
        }
        for entry in entries
    ]
    plans = _plans(journal)
    versions = dict.fromkeys((plan["id"], plan["version"]) for plan in plans)
    schedules = []
    for id, version in versions:
        evaluation = runtime.store.cached(id, version)
        if evaluation is not None:
            schedules.append(
                {
                    "plan": id,
                    "version": version,
                    "evaluation": TypeAdapter(Evaluation).dump_python(
                        replace(evaluation, routes=dict(evaluation.routes), cost=dict(evaluation.cost)), mode="json"
                    ),
                }
            )
    layers = {plan["id"]: _encode_changes(runtime.store.layer(plan["id"]), kinds) for plan in plans}

    return {
        "plan_id": plan_id,
        "journal": journal,
        "layers": layers,
        "schedules": schedules,
    }


def _plans(journal: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        change["data"]
        for entry in journal
        for change in entry["changes"]
        if change["kind"] == "plan" and "data" in change
    ]


def _encode_changes(changes: Sequence[Change], kinds: Mapping[str, type]) -> list[dict[str, Any]]:
    names = {cls: kind for kind, cls in kinds.items()}
    result = []
    for change in changes:
        cls = type(change.record) if isinstance(change, Put) else change.kind
        if cls not in names:
            continue
        if isinstance(change, Delete):
            result.append({"kind": names[cls], "id": change.id})
            continue
        record = change.record
        if isinstance(record, Day):
            record = replace(
                record,
                fields={key: value for key, value in record.fields.items() if key != SAVES},
            )
        result.append(
            {
                "kind": names[cls],
                "data": TypeAdapter(cls).dump_python(record, mode="json"),
            }
        )

    return result


def _decode_changes(
    changes: Sequence[Mapping[str, Any]],
    kinds: Mapping[str, type],
    day_id: str,
    ids: Mapping[str, str],
) -> tuple[Change, ...]:
    result = []
    for item in changes:
        cls = kinds[item["kind"]]
        if "data" not in item:
            id = ids[item["id"]] if cls is Plan else item["id"]
            if cls is Day:
                id = day_id
            result.append(Delete(cls, id))
            continue
        record = TypeAdapter(cls).validate_python(item["data"])
        if isinstance(record, Day):
            record = replace(record, id=day_id, run_of=None)
        elif isinstance(record, Plan):
            record = replace(
                record,
                id=ids[record.id],
                day_id=day_id,
                parent_id=ids.get(record.parent_id),
                group_id=ids.get(record.group_id),
            )
        result.append(Put(record))

    return tuple(result)
