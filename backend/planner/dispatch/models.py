from __future__ import annotations

import time
from datetime import date, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

NOVOSIBIRSK = ZoneInfo("Asia/Novosibirsk")
ROUTING_VERSION = 2
Text = Annotated[str, Field(min_length=1, max_length=120)]
Code = Annotated[str, Field(pattern=r"^[\w.-]{1,32}$")]
Clock = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]


def minute(value: str) -> int:
    return int(value[:2]) * 60 + int(value[3:5])


def clock(value: int) -> str:
    return f"{value // 60:02}:{value % 60:02}"


class Place(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    id: Code
    address: Text
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    start: Clock
    end: Clock

    @model_validator(mode="after")
    def window(self):
        if self.end <= self.start:
            raise ValueError("Конец рабочего интервала должен быть позже начала")
        return self


class Worker(Place):
    mode: Literal["car", "foot", "bike"] = "car"
    name: Text
    district: Text
    skills: list[Text] = Field(min_length=1, max_length=50)
    permits: dict[Text, date] = {}
    limit: int = Field(default=6, ge=1, le=50)
    absent: bool = False


class Request(Place):
    title: Text
    skill: Text
    permit: str = Field(default="", max_length=120)
    duration: int = Field(gt=0, le=720)
    urgent: bool = False
    note: str = Field(default="", max_length=500)
    actual: str = Field(default="", max_length=32)


class Job(Request):
    status: Literal["open", "assigned", "accepted", "done", "deferred"] = "open"
    owner: str = ""
    created: float = Field(default_factory=time.time)
    assigned: float | None = None
    finished: int | None = None
    travel_min: int = 0
    travel_m: int = 0
    ticket: str = ""
    delivery: str = ""
    reason: str = ""


class Entry(BaseModel):
    at: float = Field(default_factory=time.time)
    action: str
    job: str = ""
    worker: str = ""
    text: str
    reason: str = ""
    source: str = "desk"


class Transfer(BaseModel):
    """Reversible state of the two routes, without any Telegram credentials."""
    job: str
    origin: str
    target: str
    assigned: bool
    routes: dict[str, list[str]]
    elapsed: int


class Day(BaseModel):
    day: date
    routing_version: int = ROUTING_VERSION
    demo: bool = False
    revision: int = 0
    workers: dict[str, Worker] = {}
    jobs: dict[str, Job] = {}
    log: list[Entry] = []
    home_rule: bool = True
    proposals: dict[str, str] = {}
    routes: dict[str, list[str]] = {}
    started: float | None = None
    elapsed: int = 0
    transfer: Transfer | None = None

    def now(self) -> int:
        current = datetime.now(NOVOSIBIRSK)
        if self.demo:
            return 540
        if self.day != current.date():
            return 0
        return current.hour * 60 + current.minute

    def record(self, action: str, text: str, **fields):
        self.log.append(Entry(action=action, text=text, **fields))
