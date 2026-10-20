"""Независимо проверяет план: JSON PlanView из kernel.plan и необязательный DayView из kernel.day в минуту плана."""

import json
import sys
from collections import Counter
from pathlib import Path

HEADER = (
    "Проверка плана: навык, транспорт, окно, смена, порядок времён, обед, заявка не больше одного раза, "
    "инженер и заявка визита есть в плане, каждая заявка пула day.json на месте. "
    "Склад оборудования и выполненные визиты не проверяются."
)
CLEAN = "нарушений нет"
UNUSABLE = "нужны ответ kernel.plan и необязательный ответ kernel.day того же дня с at_s = planned_from * 60"


def audit(plan, day=None):
    """Находки (правило, заявка, инженер, подробности) по одной на нарушение; DayView не той минуты: ValueError."""
    if day and (day["day_id"], day["at_s"] // 60) != (plan["day"]["id"], plan["plan"]["planned_from"]):
        raise ValueError(f"day.json дня {day['day_id']} в секунду {day['at_s']}")
    orders = {order["id"]: order for order in plan["orders"]}
    engineers = {engineer["id"]: engineer for engineer in plan["engineers"]}
    findings = []
    for engineer_id, route in plan["routes"].items():
        engineer = engineers.get(engineer_id)
        visits = route["visits"]
        for index, visit in enumerate(visits):
            order = orders.get(visit["order_id"])
            for rule, detail in visit_findings(order, engineer, route, visit, visits[index - 1] if index else None):
                findings.append((rule, visit["order_id"], engineer_id, detail))
    return findings + once_findings(plan, day)


def visit_findings(order, engineer, route, visit, previous):
    """Нарушения планового визита: навык, транспорт, окно, смена, порядок времён, обед; выполненный это факт."""
    if engineer is None:
        return [("нет в плане", "инженера нет среди инженеров плана")]
    if order is None:
        return [("нет в плане", "заявки нет среди заявок плана")]
    if visit.get("frozen"):
        return []
    found = []
    skill = order["fields"].get("skill")
    if skill is not None and skill not in engineer["fields"].get("skills", []):
        found.append(("навык", f"нужен {skill}"))
    required = order["fields"].get("required_mode")
    if required and required != engineer["mode"]:
        found.append(("транспорт", f"нужен {required}, у инженера {engineer['mode']}"))
    window = order["window"]
    if window and not window["start"] <= visit["start"] <= window["end"]:
        found.append(("окно", f"начало {visit['start']}, окно {window['start']}-{window['end']}"))
    shift = engineer["window"]
    if shift and (visit["depart"] < shift["start"] or visit["start"] < shift["start"] or visit["finish"] > shift["end"]):
        found.append(("смена", f"выезд {visit['depart']}, визит {visit['start']}-{visit['finish']}, смена {shift['start']}-{shift['end']}"))
    stages = [visit["depart"], visit["arrive"], visit["start"], visit["finish"]]
    if stages != sorted(stages) or (previous and visit["depart"] < previous["finish"]):
        found.append(("порядок времён", f"отъезд, прибытие, начало, конец {stages}"))
    rest = route["break_span"]
    if rest and rest[0] < visit["finish"] and visit["start"] < rest[1]:
        found.append(("обед", f"обед {rest[0]}-{rest[1]} пересекает визит {visit['start']}-{visit['finish']}"))
    return found


def once_findings(plan, day):
    """Заявка в визитах и непоставленных не больше одного раза, и каждая заявка пула дня на месте."""
    placed = [visit["order_id"] for route in plan["routes"].values() for visit in route["visits"]]
    seen = Counter(placed + [item["order_id"] for item in plan["unassigned"]])
    owner = {visit["order_id"]: who for who, route in plan["routes"].items() for visit in route["visits"]}
    expected = day["pool"] if day else []
    found = [("повтор", key, owner.get(key), f"встречается {count} раз") for key, count in seen.items() if count > 1]
    return found + [
        ("потеряна", key, None, "нет ни в визитах, ни среди непоставленных") for key in expected if key not in seen
    ]


def render(findings):
    """Заголовок и по строке на находку или фраза, что нарушений нет."""
    lines = [
        f"{rule}: заявка {order}, инженер {engineer or '-'}: {detail}" for rule, order, engineer, detail in findings
    ]
    return "\n".join([HEADER, *(lines or [CLEAN])])


def main(argv):
    """Код выхода 0 без находок, 1 с находками, 2 без аргументов или с файлами, которые нельзя проверить."""
    if not argv:
        print("использование: audit_plan.py plan.json [day.json]", file=sys.stderr)
        return 2
    try:
        plan, *rest = (json.loads(Path(path).read_text(encoding="utf-8")) for path in argv)
        findings = audit(plan, rest[0] if rest else None)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"{UNUSABLE}: {error!r}", file=sys.stderr)
        return 2
    print(render(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
