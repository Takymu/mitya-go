"""Плагин export: выгрузка плана файлом JSON с постоянными ключами отчёта этапа 1 и текстами на языке вида."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from planner.kernel.api import Export, PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation, Metric
from planner.kernel.manifest import Manifest
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Event, Order, Plan, Route, Visit

ID = "export"
MODES = ("car", "foot", "bike", "public")
MINUTE = {"type": "integer"}
UNITS = {"m": (1000, "unit.km"), "min": (1, "unit.min"), "share": (0.01, "unit.percent")}

MANIFEST = Manifest(
    id=ID,
    version="1.0.0",
    contract="1.1",
    fields={
        "order": {"window_start": MINUTE, "window_end": MINUTE},
        "engineer": {"shift_start": MINUTE, "shift_end": MINUTE},
    },
    i18n=ID,
)


def register(api: PluginApi) -> None:
    """Выгрузка в формате json."""
    api.add("exporters", as_json, "json")


def as_json(view: View) -> Export:
    """План вида с временами валидатора, объяснениями, итогами, сравнениями с базовым и исходным планом, событиями."""
    plan = view.plan
    day = view.get(Day, plan.day_id)
    evaluation = view.evaluate(plan.routes)
    report = Report(view, view.explain(evaluation))
    interrupted = {
        engineer_id: tuple(visit for visit in route.visits if not visit.frozen)
        for engineer_id, route in view.actual().items()
    }
    used = [route for route in evaluation.routes.values() if route.visits or interrupted.get(route.engineer_id)]
    body = {
        "сценарий": day.title,
        "дата": day.date,
        "исполнители": [report.route(route, interrupted.get(route.engineer_id, ())) for route in used],
        "не_назначены": [report.unassigned(order_id) for order_id in evaluation.unassigned],
        "итого": report.totals(used, evaluation.unassigned),
        "сравнение_с_базовым_вариантом": report.comparison(_baseline(view), evaluation),
        "сравнение_с_исходным_планом": report.comparison(view.get(Plan, plan.parent_id or ""), evaluation),
        "объяснение": "\n".join(report.about()),
        "параметры_расчёта": plan.params.model_dump(mode="json"),
        "диагностика": report.diagnostics(plan),
        "история_событий": [_event(event) for event in sorted(view.all(Event), key=lambda event: event.at)],
    }
    content = json.dumps(body, ensure_ascii=False, indent=2).encode()
    return Export(f"plan-{day.date}-{plan.id}-v{plan.version}.json", "application/json", content)


@dataclass(frozen=True)
class Report:
    """Части выгрузки: ключи отчёта этапа 1, тексты объяснений и подписи показателей на языке вида."""

    view: View
    notes: tuple[Explanation, ...]

    def about(self, order_id: str | None = None, engineer_id: str | None = None) -> list[str]:
        """Объяснения заявки от любого инженера; без заявки объяснения инженера; без обоих объяснения плана."""
        return [
            self.view.text(note.message)
            for note in self.notes
            if note.order_id == order_id and (order_id is not None or note.engineer_id == engineer_id)
        ]

    def route(self, route: Route, interrupted: Sequence[Visit]) -> dict[str, Any]:
        """Строка исполнителя: смена, пробег, старт, прерванные переезды по фактам и заявки по порядку."""
        engineer = self.view.get(Engineer, route.engineer_id)
        start = self.view.start_point(engineer)
        return {
            "исполнитель": engineer.name,
            "транспорт": self.mode(engineer.mode),
            "смена": _span(engineer.fields, "shift_start", "shift_end"),
            "пробег_км": _km(route.distance_m),
            "объяснение": self.about(engineer_id=route.engineer_id),
            "старт": asdict(start.point) if start else None,
            "пройденные_прерванные_переезды": [self.visit(visit) for visit in interrupted],
            "заявки": [self.visit(visit) for visit in route.visits],
        }

    def mode(self, mode: str) -> str:
        """Вид транспорта на языке вида; вид без перевода своим именем."""
        return self.view.text(message(ID, f"mode.{mode}")) if mode in MODES else mode

    def visit(self, visit: Visit) -> dict[str, Any]:
        """Строка заявки маршрута: окно клиента, времена и метры валидатора или фактов, объяснения."""
        order = self.view.get(Order, visit.order_id)
        return {
            "заявка": visit.order_id,
            "адрес": _address(order),
            "окно": _span(order.fields if order else {}, "window_start", "window_end"),
            "прибытие": _clock(visit.arrive),
            "начало_работ": _clock(visit.start),
            "окончание": _clock(visit.finish),
            "пробег_км": _km(visit.travel_m),
            "рабочее_время_мин": visit.finish - visit.start,
            "объяснение": self.about(order_id=visit.order_id),
        }

    def unassigned(self, order_id: str) -> dict[str, Any]:
        """Заявка, не поставленная в этом расчёте, и главная причина: первая строка объяснения по порядку конфига."""
        reasons = self.about(order_id=order_id)
        return {
            "заявка": order_id,
            "адрес": _address(self.view.get(Order, order_id)),
            "причина": reasons[0] if reasons else self.view.text(message(ID, "unplaced")),
        }

    def totals(self, used: Sequence[Route], unassigned: Sequence[str]) -> dict[str, Any]:
        """Итоги по маршрутам с визитами или прерванными переездами."""
        return {
            "задействовано_исполнителей": len(used),
            "пробег_по_исполнителям_км": {route.engineer_id: _km(route.distance_m) for route in used},
            "суммарный_пробег_км": _km(sum(route.distance_m for route in used)),
            "назначено_заявок": len({visit.order_id for route in used for visit in route.visits}),
            "не_назначено_заявок": len(unassigned),
        }

    def comparison(self, other: Plan | None, evaluation: Evaluation) -> list[dict[str, Any]]:
        """Показатели плана против другого плана, оценённого тем же видом; без другого плана пусто."""
        if other is None:
            return []
        before = {metric.key: metric.value for metric in self.view.evaluate(other.routes).metrics}
        return [self.row(metric, before[metric.key]) for metric in evaluation.metrics if metric.key in before]

    def row(self, metric: Metric, before: float) -> dict[str, Any]:
        """Строка сравнения в единицах отчёта этапа 1: метры в километрах, доли в процентах, единица в названии."""
        divisor, unit = UNITS.get(metric.unit, (1, None))
        label = self.view.text(metric.label)
        return {
            "показатель": f"{label}, {self.view.text(message(ID, unit))}" if unit else label,
            "наш_план": round(metric.value / divisor, 2),
            "базовый": round(before / divisor, 2),
            "разница": round((metric.value - before) / divisor, 2),
        }

    def diagnostics(self, plan: Plan) -> dict[str, Any]:
        """Движок, зерно, бюджет, экземпляр и заметки расчёта."""
        return {
            "движок": plan.engine,
            "зерно_поиска": plan.seed,
            "лимит_времени_с": plan.time_limit_s,
            "экземпляр": plan.instance_id,
            "заметки": [self.view.text(note) for note in plan.notes],
        }


def _baseline(view: View) -> Plan | None:
    computed = (plan for plan in view.all(Plan) if plan.engine.startswith("engine-baseline@") and plan.origin != "manual")
    plans = sorted(computed, key=lambda plan: plan.basis)
    return plans[-1] if plans else None


def _event(event: Event) -> dict[str, Any]:
    return {"id": event.id, "at": _clock(event.at), "kind": event.kind, "data": dict(event.data)}


def _address(order: Order | None) -> str:
    return order.point.address if order and order.point else ""


def _span(fields: Mapping[str, Any], start: str, end: str) -> str:
    first, last = fields.get(start), fields.get(end)
    return "" if first is None or last is None else f"{_clock(int(first))}-{_clock(int(last))}"


def _clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _km(metres: int) -> float:
    return round(metres / 1000, 2)
