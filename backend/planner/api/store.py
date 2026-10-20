"""Хранилище планов в памяти процесса со сбросом на диск."""

from __future__ import annotations

import hashlib
import itertools
import json
import threading
from dataclasses import dataclass, field
from datetime import datetime

from planner.core.models import Diff, Plan, Scenario
from planner.core.persistence import write_json
from planner.core.validate import Geo
from planner.paths import PLANS_DIR

_counter = itertools.count(1)
_lock = threading.Lock()


def next_plan_id(prefix: str = "p") -> str:
    with _lock:
        while True:
            plan_id = f"{prefix}{next(_counter):04d}"
            if not store.has(plan_id):
                return plan_id


@dataclass
class PlanRecord:
    plan: Plan
    scenario: Scenario
    baseline: Plan | None = None
    diff: Diff | None = None
    variants: list[dict] = field(default_factory=list)
    selected_plan_id: str | None = None
    family_id: str = ""
    operation_id: str | None = None
    operation_key: str = ""
    edited_at: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))
    _geo: Geo | None = field(default=None, repr=False)
    _geo_key: str | tuple[str, ...] = field(default="", repr=False)

    @property
    def id(self) -> str:
        return self.plan.id

    @property
    def geo(self) -> Geo:
        """Индексация точек, пересобираемая при изменении состава заявок."""
        key = hashlib.blake2b(self.scenario.model_dump_json().encode(), digest_size=16).hexdigest()
        if self._geo is None or self._geo_key != key:
            self._geo = Geo(self.scenario)
            self._geo_key = key
        return self._geo


class PlanStore:
    def __init__(self) -> None:
        self._records: dict[str, PlanRecord] = {}
        self.lock = threading.RLock()

    def _index(self) -> dict:
        try:
            return json.loads((PLANS_DIR / "_index.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"selected": {}, "scenarios": {}, "operations": {}}

    def _save_index(self, index: dict) -> None:
        write_json(PLANS_DIR / "_index.json", index)

    def put(self, record: PlanRecord, *, make_current: bool = True) -> PlanRecord:
        with self.lock:
            if not record.family_id:
                parent = record.plan.parent_plan_id
                if parent and self.has(parent):
                    record.family_id = self.get(parent).family_id or parent
                else:
                    record.family_id = min((v["plan_id"] for v in record.variants), default=record.id)
            self._dump(record)
            index = self._index()
            if record.family_id not in index["selected"]:
                selected = record.selected_plan_id or record.id
                index["selected"][record.family_id] = selected
                if make_current:
                    index["scenarios"][record.scenario.id] = selected
            if record.operation_id:
                index["operations"][record.operation_id] = {"plan_id": record.id, "key": record.operation_key}
            self._save_index(index)
            self._records[record.id] = record
            return record

    def get(self, plan_id: str) -> PlanRecord:
        with self.lock:
            record = self._records.get(plan_id)
            if record is None:
                if not self._valid_id(plan_id):
                    raise KeyError(plan_id)
                try:
                    payload = json.loads((PLANS_DIR / f"{plan_id}.json").read_text(encoding="utf-8"))
                    if "scenario" not in payload:
                        raise KeyError(plan_id)
                    record = PlanRecord(
                        plan=Plan.model_validate(payload["plan"]),
                        scenario=Scenario.model_validate(payload["scenario"]),
                        baseline=Plan.model_validate(payload["baseline"]) if payload.get("baseline") else None,
                        diff=Diff.model_validate(payload["diff"]) if payload.get("diff") else None,
                        variants=payload.get("variants", []),
                        selected_plan_id=payload.get("selected_plan_id"),
                        family_id=payload.get("family_id", plan_id),
                        operation_id=payload.get("operation_id"),
                        operation_key=payload.get("operation_key", ""),
                        edited_at=payload.get("edited_at"),
                        created_at=payload.get("created_at", ""),
                    )
                except (OSError, ValueError, KeyError) as exc:
                    raise KeyError(plan_id) from exc
                self._records[plan_id] = record
            record.selected_plan_id = self._index()["selected"].get(record.family_id, record.selected_plan_id)
            return record

    @staticmethod
    def _valid_id(plan_id: str) -> bool:
        return bool(plan_id) and len(plan_id) <= 160 and all(c.isalnum() or c in "_-+" for c in plan_id)

    def has(self, plan_id: str) -> bool:
        return plan_id in self._records or (
            self._valid_id(plan_id) and (PLANS_DIR / f"{plan_id}.json").is_file()
        )

    def _all(self) -> tuple[PlanRecord, ...]:
        ids = {*self._records, *(path.stem for path in PLANS_DIR.glob("*.json") if path.name != "_index.json")}
        return tuple(self.get(plan_id) for plan_id in sorted(ids))

    def rename(self, plan_id: str, name: str) -> PlanRecord:
        with self.lock:
            record = self.get(plan_id)
            record.plan.name = name
            for sibling in self._all():
                sibling.variants = [
                    {**item, "name": name} if item["plan_id"] == plan_id else item
                    for item in sibling.variants
                ]
                if sibling.id == plan_id or any(item["plan_id"] == plan_id for item in sibling.variants):
                    self._dump(sibling)
            return record

    def delete(self, plan_id: str) -> None:
        with self.lock:
            record = self.get(plan_id)
            index = self._index()
            if record.plan.kind == "baseline":
                raise ValueError("Базовый план нельзя удалить.")
            if plan_id in (*index["selected"].values(), *index["scenarios"].values()):
                raise ValueError("Перед удалением выберите другой план исполнения.")
            records = self._all()
            if any(item.plan.parent_plan_id == plan_id or (item.diff and item.diff.before_plan_id == plan_id) for item in records):
                raise ValueError("Сначала удалите планы, созданные на основе этого плана.")
            for sibling in records:
                if sibling.id != plan_id and any(item["plan_id"] == plan_id for item in sibling.variants):
                    sibling.variants = [item for item in sibling.variants if item["plan_id"] != plan_id]
                    self._dump(sibling)
            (PLANS_DIR / f"{plan_id}.json").unlink()
            self._records.pop(plan_id, None)
            index["operations"] = {key: item for key, item in index["operations"].items() if item["plan_id"] != plan_id}
            self._save_index(index)

    def current(self, scenario_id: str) -> PlanRecord | None:
        plan_id = self._index()["scenarios"].get(scenario_id)
        try:
            return self.get(plan_id) if plan_id else None
        except KeyError:
            return None

    def operation(self, operation_id: str | None, key: str) -> PlanRecord | None:
        if not operation_id:
            return None
        entry = self._index()["operations"].get(operation_id)
        if entry is None:
            return None
        if entry["key"] != key:
            raise ValueError("Этот номер операции уже использован для другого изменения.")
        return self.get(entry["plan_id"])

    def remember_operation(self, operation_id: str | None, key: str, plan_id: str) -> None:
        if operation_id:
            with self.lock:
                index = self._index()
                index["operations"][operation_id] = {"plan_id": plan_id, "key": key}
                self._save_index(index)

    def undo_target(self, plan_id: str) -> str | None:
        record = self.get(plan_id)
        parent_id = record.plan.parent_plan_id
        if record.plan.origin != "manual" or not parent_id or (record.operation_key and not record.operation_key.startswith("manual:")):
            return None
        try:
            parent = self.get(parent_id)
        except KeyError:
            return None
        if parent.scenario.id != record.scenario.id or parent.plan.planned_from != record.plan.planned_from:
            return None
        if parent.plan.event != record.plan.event:
            return None
        return parent_id

    def select(self, plan_id: str, *, reason: str | None = None) -> PlanRecord:
        with self.lock:
            record = self.get(plan_id)
            index = self._index()
            previous_id = index["scenarios"].get(record.scenario.id)
            if reason and previous_id != plan_id:
                previous = self.get(previous_id) if previous_id and self.has(previous_id) else None
                index.setdefault("execution_log", []).append({
                    "action": reason, "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "scenario_id": record.scenario.id, "from_plan": previous_id, "to_plan": plan_id,
                    "from_execution": previous.scenario.execution_id if previous else None,
                    "to_execution": record.scenario.execution_id,
                })
            index["selected"][record.family_id] = plan_id
            index["scenarios"][record.scenario.id] = plan_id
            self._save_index(index)
            for sibling in self._records.values():
                if sibling.family_id == record.family_id:
                    sibling.selected_plan_id = plan_id
            record.selected_plan_id = plan_id
            return record

    def _dump(self, record: PlanRecord) -> None:
        if not self._valid_id(record.id):
            raise ValueError("Некорректный номер плана.")
        payload = {
                "schema_version": 2,
                "plan": record.plan.model_dump(mode="json"),
                "scenario": record.scenario.model_dump(mode="json"),
                "baseline": record.baseline.model_dump(mode="json") if record.baseline else None,
                "diff": record.diff.model_dump(mode="json") if record.diff else None,
                "variants": record.variants,
                "selected_plan_id": record.selected_plan_id,
                "created_at": record.created_at,
                "family_id": record.family_id,
                "operation_id": record.operation_id,
                "operation_key": record.operation_key,
                "edited_at": record.edited_at,
            }
        write_json(PLANS_DIR / f"{record.id}.json", payload)


store = PlanStore()
