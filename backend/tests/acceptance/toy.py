"""Малые детерминированные дни toy-* для приёмки: DAYS в байтах сценария JSON, REVIEWS и FACTORS для засева."""

import json
import math

OFFICE = (55.7, 37.7)
DATE = "2026-08-18"
KM_LAT = 0.009
KM_LON = KM_LAT / math.cos(math.radians(OFFICE[0]))
DEFAULT_SHIFT = ("09:00", "14:00")
CONNECTION = {"skill": "connection", "work_type": "Подключение", "priority_tier": 2}
LOCAL = {"skill": "local", "work_type": "Локальная заявка", "priority_tier": 3}
HOUSE = frozenset({"floor", "elevator", "entrances", "apartments", "wiring", "gigabit"})


def spot(label, north=0.0, east=0.0):
    """Точка в километрах к северу и востоку от офиса."""
    return {
        "address": label,
        "lat": round(OFFICE[0] + north * KM_LAT, 6),
        "lon": round(OFFICE[1] + east * KM_LON, 6),
    }


def engineer(name, skills, north=0.0, east=0.0, shift=DEFAULT_SHIFT):
    """Инженер на машине со штатом toy: старт в точке относительно офиса."""
    return {
        "id": name,
        "name": name,
        "skills": skills,
        "transport": "car",
        "shift_start": shift[0],
        "shift_end": shift[1],
        "start": spot(f"{name} start", north, east),
        "workforce_id": "toy",
    }


def order(name, kind, duration, window, north=0.0, east=0.0, **extra):
    """Заявка вида kind (LOCAL, CONNECTION или своё) в точке относительно офиса."""
    start, end = window
    house = {key: value for key, value in extra.items() if key in HOUSE}
    record = {
        "id": name,
        "address": f"{name} address",
        "duration_min": duration,
        "window_start": start,
        "window_end": end,
        **spot(f"{name} address", north, east),
        **kind,
        **{key: value for key, value in extra.items() if key not in HOUSE},
    }
    if house:
        record["attributes"] = house
    return record


def emergency(name, duration, window, north=0.0, east=0.0, **extra):
    """Авария первого яруса."""
    kind = {"skill": "emergency", "priority": "urgent", "priority_tier": 1}
    return order(name, kind, duration, window, north, east, **extra)


def appear(at, item):
    """Событие urgent_order с заявкой item."""
    return {"type": "urgent_order", "time": at, "order": item}


def day(name, engineers, orders=(), events=()):
    """Сценарий JSON одного дня в байтах."""
    scenario = {
        "id": name,
        "name": name,
        "date": DATE,
        "office": spot("office"),
        "orders": list(orders),
        "engineers": list(engineers),
        "events": list(events),
    }
    return json.dumps(scenario, ensure_ascii=False).encode()


def repairs(prefix, count, window, duration=40):
    """Локальные ремонты prefix1..prefixN, номер дополнен нулями до числа цифр N."""
    return [
        order(f"{prefix}{number:0{len(str(count))}d}", LOCAL, duration, window)
        for number in range(1, count + 1)
    ]


def rate_tier(name, top_skills, top_shift=DEFAULT_SHIFT):
    """День R2: RT-TOP и RT-LOW, две заявки окном 10:00-12:00."""
    engineers = [
        engineer("RT-TOP", top_skills, shift=top_shift),
        engineer("RT-LOW", ["local"]),
    ]
    return day(name, engineers, repairs("RT-", 2, ("10:00", "12:00")))


FACTOR_ORDERS = {
    "FX-F4": {"floor": 4, "elevator": False},
    "FX-F5": {"floor": 5, "elevator": False},
    "FX-F10": {"floor": 10, "elevator": False},
    "FX-F12L": {"floor": 12, "elevator": True},
    "FX-READY": {"floor": 3, "elevator": True, "wiring": "ready"},
    "FX-COMPLEX": {"floor": 3, "elevator": True, "wiring": "complex"},
    "FX-NETWORK": {"floor": 3, "elevator": True, "entrances": 5, "apartments": 120},
    "FX-SUM-ABOVE-2": {
        "floor": 20,
        "elevator": False,
        "entrances": 50,
        "apartments": 5000,
        "wiring": "complex",
        "gigabit": True,
    },
}


GLOBAL = {
    "skill": "emergency",
    "work_type": "Глобальная проблема",
    "description": "авария",
    "priority_tier": 1,
}


def factor_day():
    """День D4: подключения по строкам таблицы, заявка без данных и авария с сетью 5 подъездов и 120 квартир."""
    orders = [
        order(
            name,
            GLOBAL if name == "FX-NETWORK" else CONNECTION,
            80 if name == "FX-NETWORK" else 70,
            DEFAULT_SHIFT,
            **FACTOR_ORDERS.get(name, {}),
        )
        for name in [*FACTOR_ORDERS, "FX-NO-DATA"]
    ]
    return day(
        "toy-factors",
        [engineer("FX-ONE", ["connection", "local", "emergency"])],
        orders,
    )


DAYS = {
    "toy-tier-conflict": day(
        "toy-tier-conflict",
        [engineer("TC-ONE", ["local", "emergency"])],
        repairs("TC-R", 3, ("10:30", "12:00")),
        [appear("10:00", emergency("TC-U", 150, ("10:00", "12:00")))],
    ),

    "toy-rec": day(
        "toy-rec",
        [engineer("RC-ONE", ["local", "connection"], shift=("09:00", "17:00"))],
        [
            order("RC-1", CONNECTION, 70, ("09:00", "09:15")),
            order("RC-2", LOCAL, 40, ("12:00", "13:00")),
            order("RC-3", LOCAL, 40, ("14:00", "15:00")),
            order("RC-4", CONNECTION, 70, ("09:00", "09:15")),
            order("RC-5", CONNECTION, 70, ("09:00", "09:10")),
        ],
    ),

    "toy-rate-tier-a": rate_tier("toy-rate-tier-a", ["local"]),
    "toy-rate-tier-b": rate_tier("toy-rate-tier-b", ["connection"]),
    "toy-rate-tier-c": rate_tier("toy-rate-tier-c", ["local"], ("14:00", "18:00")),
    "toy-rate-transition": day(
        "toy-rate-transition",
        [
            engineer("RS-P", ["emergency"]),
            engineer("RS-Q", ["emergency"]),
            engineer("RS-Z", ["emergency"]),
            engineer("RS-T", ["local", "connection"], north=10),
            engineer("RS-G", ["local"]),
        ],
        [
            order("RS-DONE", CONNECTION, 70, ("09:00", "09:10"), north=10),
            order("RS-GDONE", LOCAL, 40, ("09:00", "09:10")),
            order("RS-FREE", LOCAL, 40, ("12:00", "13:00")),
        ],
    ),
    "toy-neighbor-far": day(
        "toy-neighbor-far",
        [engineer("NF-N", ["local"], north=1), engineer("NF-F", ["local"], north=12)],
        repairs("NF-", 3, ("10:00", "13:00")),
    ),

    "toy-accident": day(
        "toy-accident",
        [
            engineer("AC-A", ["local", "emergency"], shift=("10:00", "15:00")),
            engineer("AC-B", ["local", "emergency"], shift=("10:00", "15:00")),
        ],
        [
            order("AC-1", LOCAL, 40, ("10:00", "11:00"), north=6),
            order("AC-2", LOCAL, 40, ("10:00", "11:00"), north=-6, east=3),
        ],
        [
            appear("10:10", emergency("AC-U", 60, ("10:10", "14:00"), north=-6, east=-2)),
            appear("10:30", emergency("AC-U2", 30, ("10:30", "14:00"), north=2, east=6)),
        ],
    ),

    "toy-capacity": day(
        "toy-capacity",
        [
            engineer(f"CP-{number}", ["local"], shift=("10:00", "15:00"))
            for number in range(1, 4)
        ],
        repairs("CP-O", 30, ("12:00", "14:00")),
    ),
    "toy-duration-boundary": day(
        "toy-duration-boundary",
        [engineer("DB-ONE", ["connection", "local"])],
        [
            order("DB-A", CONNECTION, 70, ("09:00", "09:10")),
            order("DB-B", LOCAL, 30, ("09:00", "10:20")),
        ],
    ),
    "toy-old-json": day(
        "toy-old-json",
        [engineer("OJ-ONE", ["connection", "local"])],
        [
            order("OJ-1", CONNECTION, 85, DEFAULT_SHIFT),
            order("OJ-2", LOCAL, 45, DEFAULT_SHIFT),
            order("OJ-3", CONNECTION, 70, DEFAULT_SHIFT),
        ],
    ),
    "toy-factors": factor_day(),

    "toy-home": day(
        "toy-home",
        [
            engineer("HM-N", ["connection", "local"], shift=("09:00", "17:00")),
            engineer("HM-F", ["connection", "local"], north=5, shift=("09:00", "17:00")),
        ],
        [
            order("HM-1", CONNECTION, 70, ("10:00", "14:00"), north=3, east=2),
            order("HM-2", CONNECTION, 70, ("10:00", "14:00"), north=3, east=-2),
            order("HM-3", CONNECTION, 70, ("10:00", "14:00"), north=4, east=1),
            order("HM-4", CONNECTION, 70, ("10:00", "14:00"), north=4, east=-1),
        ],
    ),

    "toy-house": day(
        "toy-house",
        [engineer("HS-ONE", ["connection"])],
        [
            order(
                name,
                CONNECTION,
                70,
                DEFAULT_SHIFT,
                address="Демо, ул. Дом, 1",
                address_normalized="демо ул дом 1",
            )
            for name in ("HS-1", "HS-2")
        ],
    ),


    "toy-duration-day": day(
        "toy-duration-day",
        [
            engineer("DD-A", ["connection", "local"], shift=("09:00", "17:00")),
            engineer("DD-B", ["connection", "local"], shift=("09:00", "17:00")),
        ],
        [
            order("DD-EARLY1", CONNECTION, 70, ("09:00", "10:00")),
            order("DD-EARLY2", CONNECTION, 70, ("09:00", "10:00")),
            order("DD-LATE1", CONNECTION, 70, ("13:00", "15:00")),
            order("DD-LATE2", CONNECTION, 70, ("13:00", "15:00")),
        ],
    ),

    "toy-past": day(
        "toy-past",
        [
            engineer("PS-A", ["local", "emergency"], shift=("09:00", "17:00")),
            engineer("PS-B", ["local"], shift=("09:00", "17:00")),
            engineer("PS-C", ["local"], shift=("09:00", "17:00")),
        ],
        [
            *[order(f"PS-{number}", LOCAL, 40, ("09:00", "15:00")) for number in range(1, 9)],
            *[order(f"PS-{number}", LOCAL, 40, ("13:00", "15:00")) for number in range(9, 12)],
            *[order(f"PS-{number}", LOCAL, 40, ("14:00", "15:00")) for number in range(12, 15)],
        ],
        [appear("12:30", emergency("PS-U", 60, ("12:30", "15:00")))],
    ),

    "toy-executor": day(
        "toy-executor",
        [
            engineer("EX-A", ["local", "emergency"], north=15),
            engineer("EX-B", ["local", "emergency"], east=-2),
            engineer("EX-C", ["local", "emergency"], east=2),
            engineer("EX-D", ["local"], north=0.5),
        ],
        events=[appear("10:00", emergency("EX-U", 60, ("10:00", "13:00")))],
    ),
    "toy-two-emergencies": day(
        "toy-two-emergencies",
        [engineer("TE-E", ["local", "emergency"]), engineer("TE-L", ["local"])],
        repairs("TE-", 2, ("10:00", "13:00")),
        [
            appear("10:00", emergency("TE-U1", 60, ("10:00", "13:00"), north=1)),
            appear("10:00", emergency("TE-U2", 60, ("10:00", "13:00"), north=-1)),
        ],
    ),
}

REVIEWS = {
    "toy-rate-tier-a": {"RT-TOP": {5: 45}, "RT-LOW": {3: 10}},
    "toy-rate-tier-b": {"RT-TOP": {5: 45}, "RT-LOW": {3: 10}},
    "toy-rate-tier-c": {"RT-TOP": {5: 45}, "RT-LOW": {3: 10}},
    "toy-rate-transition": {
        "RS-P": {5: 1},
        "RS-Q": {5: 32, 4: 8},
        "RS-T": {5: 16, 4: 2},
        "RS-G": {5: 10, 4: 10},
    },
    "toy-neighbor-far": {"NF-N": {5: 40, 4: 5}, "NF-F": {5: 45}},
    "toy-executor": {"EX-A": {5: 45}, "EX-B": {3: 10}, "EX-C": {5: 10, 4: 10}},
}

FACTORS = {"toy-factors": FACTOR_ORDERS}
