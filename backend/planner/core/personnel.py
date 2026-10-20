"""Рейтинг по отзывам о выполненной работе и устойчивые личности специалистов."""

from __future__ import annotations

import hashlib
import json
import random
import threading
from datetime import datetime

from planner.core.duration import stable_seed
from planner.core.models import Engineer, Scenario
from planner.core.persistence import write_json
from planner.core.stage2_config import settings
from planner.paths import RUNTIME_DIR

PERSONNEL_PATH = RUNTIME_DIR / "personnel.json"
_lock = threading.RLock()


def workforce_id(scenario: Scenario) -> str:
    return "vostok" if scenario.id == "demo" else scenario.id


def person_key(engineer: Engineer) -> str:
    return f"{engineer.workforce_id}:{engineer.id}"


def _read() -> dict:
    try:
        return json.loads(PERSONNEL_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema_version": 1, "completions": {}, "feedback": {}}


def seed_reviews(engineer: Engineer) -> list[int]:
    if not engineer.workforce_id or engineer.workforce_id == "toy":
        return []
    # Класс резерва воспроизводим и не меняется из-за случайного малого n.
    if engineer.reserve:
        if "-X" in engineer.id:
            return [5] * 54 + [4] * 6
        if "-G" in engineer.id:
            return [5] * 20 + [4] * 40
        if "-L" in engineer.id:
            return [3] * 40 + [4] * 20
    rng = random.Random(stable_seed(f"reviews|{person_key(engineer)}"))
    group = 0 if "-X" in engineer.id else 1 if "-G" in engineer.id else 2 if "-L" in engineer.id else rng.randrange(5)
    if group == 4:
        return []
    choices = ([5] * 9 + [4]) if group == 0 else ([5, 4, 4] if group == 1 else [3, 3, 4])
    return [rng.choice(choices) for _ in range(rng.randint(45, 90))]


def rating(engineer: Engineer, data: dict | None = None) -> dict:
    data = data if data is not None else _read()
    seeded = seed_reviews(engineer)
    reviews = [review for review in data["feedback"].values() if review["person_key"] == person_key(engineer)]
    stars = [*seeded, *(review["stars"] for review in reviews)]
    config = settings()["rating"]
    score = (sum(stars) + config["prior_count"] * config["prior_mean"]) / (len(stars) + config["prior_count"])
    tier = "excellent" if score >= config["excellent_from"] else "good" if score >= config["good_from"] else "lower"
    return {
        "average": round(sum(stars) / len(stars), 3) if stars else None,
        "count": len(stars), "score": round(score, 6), "tier": tier,
        "synthetic_count": len(seeded), "feedback_count": len(reviews),
        "reviews": [*sorted(reviews, key=lambda review: review["updated_at"], reverse=True),
                    *({"stars": stars} for stars in reversed(seeded))],
        "synthetic_recent": seeded[-5:], "prior_mean": config["prior_mean"], "prior_count": config["prior_count"],
    }


def prepare_ratings(scenario: Scenario) -> None:
    data = _read()
    for engineer in scenario.engineers:
        engineer.workforce_id = engineer.workforce_id or workforce_id(scenario)
        summary = rating(engineer, data)
        engineer.rating_average = summary["average"]
        engineer.rating_count = summary["count"]
        engineer.rating_score = summary["score"]
        engineer.rating_tier = summary["tier"]
        engineer.rating_source = "Синтетическая история и отзывы демо" if summary["feedback_count"] else "Синтетическая история" if summary["synthetic_count"] else "Нет отзывов"


def completion_id(scenario: Scenario, order_id: str) -> str:
    identity = f"{scenario.id}|{scenario.date}|{order_id}"
    if scenario.execution_id:
        identity = f"{scenario.execution_id}|{identity}"
    return hashlib.sha256(identity.encode()).hexdigest()[:24]


def facts(scenario: Scenario, data: dict | None = None) -> list[dict]:
    data = data if data is not None else _read()
    return [work for work in data["completions"].values()
            if work["scenario_id"] == scenario.id and work["date"] == scenario.date
            and work.get("execution_id", "") == scenario.execution_id]


def completion(scenario: Scenario, order_id: str) -> dict | None:
    return _read()["completions"].get(completion_id(scenario, order_id))


def complete(scenario: Scenario, order_id: str, engineer: Engineer, finished_at: str, plan_id: str) -> dict:
    with _lock:
        data = _read()
        identity = completion_id(scenario, order_id)
        existing = data["completions"].get(identity)
        if existing:
            if existing["person_key"] != person_key(engineer):
                raise ValueError("Работа уже завершена другим специалистом.")
            return existing
        result = {
            "id": identity, "scenario_id": scenario.id, "date": scenario.date, "order_id": order_id,
            "execution_id": scenario.execution_id,
            "engineer_id": engineer.id, "engineer_name": engineer.name, "workforce_id": engineer.workforce_id,
            "person_key": person_key(engineer), "finished_at": finished_at, "plan_id": plan_id,
            "source": "simulation", "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        data["completions"][identity] = result
        write_json(PERSONNEL_PATH, data)
        return result


def leave_feedback(identity: str, stars: int, comment: str = "") -> dict:
    if not 1 <= stars <= 5:
        raise ValueError("Оценка должна быть от 1 до 5.")
    with _lock:
        data = _read()
        work = data["completions"].get(identity)
        if work is None:
            raise ValueError("Оценить можно только завершённую работу.")
        feedback = {
            "completion_id": identity, "person_key": work["person_key"], "order_id": work["order_id"],
            "engineer_id": work["engineer_id"], "engineer_name": work["engineer_name"],
            "stars": stars, "comment": comment,
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"), "source": "simulation",
            "execution_id": work.get("execution_id", ""),
        }
        data["feedback"][identity] = feedback
        write_json(PERSONNEL_PATH, data)
        return feedback


def feedback_for(identity: str) -> dict | None:
    return _read()["feedback"].get(identity)


def withdraw_feedback(identity: str) -> None:
    with _lock:
        data = _read()
        if identity not in data["completions"]:
            raise ValueError("Работа не найдена.")
        data["feedback"].pop(identity, None)
        write_json(PERSONNEL_PATH, data)
