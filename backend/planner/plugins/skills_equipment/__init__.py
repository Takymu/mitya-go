"""Плагин skills-equipment: кто может обслуживать заявку по навыку и транспорту, оборудование бригады на день."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from functools import partial

import yaml
from pydantic import BaseModel, Field

from planner.kernel import FROZEN, KERNEL
from planner.kernel.api import Nodes, PluginApi, View
from planner.kernel.evaluation import Evaluation, Explanation
from planner.kernel.manifest import Manifest
from planner.kernel.messages import Message, message
from planner.kernel.records import Engineer, Order, Vehicle
from planner.kernel.settings import DEPLOYER_ONLY
from planner.kernel.terms import Allowed, Capacity, Constraint, Demand
from planner.plugins.skills_equipment.equipment import Equipment, load_equipment

PLUGIN = "skills-equipment"
TEXT = {"type": "string"}


class Settings(BaseModel):
    """Учитывать ли оборудование и справочник оборудования в папке данных (только деплойер)."""

    model_config = FROZEN

    equipment: bool = True
    config: str = Field(default="config/equipment.yaml", json_schema_extra=DEPLOYER_ONLY)


MANIFEST = Manifest(
    id=PLUGIN,
    version="1.0.0",
    contract="1.0",
    provides=("skills", "equipment"),
    uses=("allowed",),
    settings=Settings.model_json_schema(),
    fields={
        "order": {
            "skill": TEXT,
            "required_mode": TEXT,
            "work_type": TEXT,
            "hd_type": TEXT,
            "equipment": {"type": "object", "additionalProperties": {"type": "integer"}},
        },
        "engineer": {"skills": {"type": "array", "items": TEXT}},
    },
    i18n=PLUGIN,
)


def register(api: PluginApi) -> None:
    """Читает справочник оборудования и регистрирует вклады; без справочника навыки и транспорт остаются."""
    try:
        equipment: Equipment | None = load_equipment(api.data_dir / Settings.model_validate(api.settings).config)
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
        equipment = None
    api.add("constraints", partial(constraints, equipment))
    api.add("explanations", partial(explain, equipment))


def constraints(equipment: Equipment | None, view: View, nodes: Nodes) -> Iterator[Constraint]:
    """Allowed заявок, с оборудованием Demand и остаток запаса Capacity; без справочника заметка в сборке движка."""
    counted = Settings.model_validate(view.settings).equipment
    if counted and equipment is None and view.supports is not None:
        view.note(message(PLUGIN, "no-config"))
    engineers = [view.get(Engineer, engineer_id) for engineer_id in nodes.start_node]
    for order_id in nodes.order_node:
        order = view.get(Order, order_id)
        yield Allowed(order_id, frozenset(engineer.id for engineer in engineers if fits(engineer, order, view)))
        if counted and equipment:
            yield from (Demand(order_id, kind, amount) for kind, amount in equipment.needs(order).items())
    if counted and equipment:
        for engineer in engineers:
            spent = spent_by(equipment, engineer.id, view)
            yield from (
                Capacity(engineer.id, kind, max(0, stock - spent.get(kind, 0)))
                for kind, stock in equipment.stock.items()
            )


def fits(engineer: Engineer, order: Order, view: View) -> bool:
    """Навык заявки есть у инженера, а нужный ей транспорт совпадает с его видом транспорта."""
    skill = order.fields.get("skill")
    required = order.fields.get("required_mode")
    return (skill is None or skill in engineer.fields.get("skills", ())) and required in (None, mode_of(engineer, view))


def mode_of(engineer: Engineer, view: View) -> str:
    """Вид транспорта инженера: машины парка, если она задана, иначе свой."""
    vehicle = view.get(Vehicle, engineer.vehicle_id) if engineer.vehicle_id else None
    return vehicle.mode if vehicle else engineer.mode


def spent_by(equipment: Equipment, engineer_id: str, view: View) -> Mapping[str, int]:
    """Оборудование, ушедшее на замороженные визиты инженера."""
    state = view.day.engineers.get(engineer_id)
    spent: dict[str, int] = {}
    for visit in state.done if state else ():
        for kind, amount in equipment.needs(view.get(Order, visit.order_id)).items():
            spent[kind] = spent.get(kind, 0) + amount
    return spent


def explain(equipment: Equipment | None, evaluation: Evaluation, view: View) -> Iterator[Explanation]:
    """Кому не по силам непоставленная заявка, что подошло у поставленной и какого оборудования не хватило."""
    engineers = active(view)
    for order_id in evaluation.unassigned:
        order = view.get(Order, order_id)
        for reason in unplaced(equipment, order, engineers, view) if order else ():
            yield Explanation(reason, order_id=order_id, topic="skills")
    for engineer_id, route in evaluation.routes.items():
        for visit in route.visits:
            order = view.get(Order, visit.order_id)
            engineer = view.get(Engineer, engineer_id)
            yield from placed(order, engineer, view) if order and engineer else ()
    for violation in evaluation.violations:
        if equipment and violation.message.key == f"{KERNEL}.violation.capacity":
            found = violation.message.params
            kind = str(found["kind"])
            spent = spent_by(equipment, violation.engineer_id or "", view).get(kind, 0)
            short = message(
                PLUGIN,
                "equipment-short",
                title=equipment.title(kind),
                need=int(found["need"]) + spent,
                have=equipment.stock.get(kind, 0),
            )
            yield Explanation(short, order_id=violation.order_id, engineer_id=violation.engineer_id, topic="equipment")


def unplaced(equipment: Equipment | None, order: Order, engineers: list[Engineer], view: View) -> tuple[Message, ...]:
    """Причины, по которым заявку некому взять: нет навыка, инженеры с ним выбыли, нет транспорта или запаса."""
    skill = order.fields.get("skill")
    skilled = [engineer for engineer in engineers if skill is None or skill in engineer.fields.get("skills", ())]
    if not skilled:
        if not skill:
            return ()
        off = any(skill in engineer.fields.get("skills", ()) for engineer in view.all(Engineer))
        return (message(PLUGIN, "skill-off" if off else "no-skill", skill=skill),)
    carried = [engineer for engineer in skilled if fits(engineer, order, view)]
    if not carried:
        return (message(PLUGIN, "no-transport", transport=order.fields["required_mode"]),)
    needs = equipment.needs(order) if equipment and Settings.model_validate(view.settings).equipment else {}
    if needs and all(lacks(equipment, needs, engineer.id, view) for engineer in carried):
        return tuple(
            message(PLUGIN, "no-equipment", title=equipment.title(kind), amount=amount)
            for kind, amount in needs.items()
        )
    return ()


def lacks(equipment: Equipment, needs: Mapping[str, int], engineer_id: str, view: View) -> bool:
    """Не хватает ли остатка утреннего запаса инженера на одну эту заявку."""
    spent = spent_by(equipment, engineer_id, view)
    return any(amount > equipment.stock.get(kind, 0) - spent.get(kind, 0) for kind, amount in needs.items())


def placed(order: Order, engineer: Engineer, view: View) -> Iterator[Explanation]:
    """Строки поставленной заявки: навык и нужный ей транспорт, если они правда есть у инженера."""
    skill = order.fields.get("skill")
    required = order.fields.get("required_mode")
    if skill and skill in engineer.fields.get("skills", ()):
        yield Explanation(message(PLUGIN, "skill-ok", skill=skill), order.id, engineer.id, "skills")
    if required and required == mode_of(engineer, view):
        yield Explanation(message(PLUGIN, "transport-ok", transport=required), order.id, engineer.id, "skills")


def active(view: View) -> list[Engineer]:
    """Инженеры дня, кроме выбывших."""
    closed = {engineer_id for engineer_id, state in view.day.engineers.items() if state.closed}
    return [engineer for engineer in view.all(Engineer) if engineer.id not in closed]
