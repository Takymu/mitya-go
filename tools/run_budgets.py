"""Утренние расчёты дней с бюджетами поиска по HTTP: budgets.csv, budgets.json и env.txt."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
MORNING_S = 8 * 3600
POLL_S = 0.2
OUTPUTS = ("budgets.csv", "budgets.json", "env.txt")
LEADING_METRICS = (
    ("coverage-tiers.emergency", "emergency"),
    ("kernel.placed", "placed"),
    ("kernel.engineers", "engineers"),
    ("kernel.distance", "distance_m"),
)


def build_row(day: str, budget: int, seed: int, elapsed_s: float, view: dict) -> dict:
    """Строка таблицы: бюджет и время расчёта, затем показатели по ярусам цели и поля плана."""
    metrics = {metric["key"]: metric["value"] for metric in view["metrics"]}
    plan = view["plan"]
    row = {"day": day, "budget_s": budget, "time_limit_s": budget, "no_improve_s": budget, "seed": seed}
    row["elapsed_s"] = round(elapsed_s, 2)
    row |= {column: metrics[key] for key, column in LEADING_METRICS if key in metrics}
    row |= {"engine": plan["engine"], "plan_seed": plan["seed"], "plan_time_limit_s": plan["time_limit_s"]}
    return row | {"notes": " ".join(note["key"] for note in plan["notes"])}


def finished(client: httpx.Client, operation: dict, wait_s: float) -> dict:
    """Операция, дошедшая до конца, или отмена на сервере и TimeoutError через wait_s."""
    deadline = time.monotonic() + wait_s
    while operation["state"] == "running":
        if time.monotonic() > deadline:
            client.post(f"/api/operations/{operation['id']}/cancel")
            raise TimeoutError(operation["id"])
        time.sleep(POLL_S)
        operation = client.get(f"/api/operations/{operation['id']}").raise_for_status().json()
    return operation


def load_day(client: httpx.Client, name: str) -> str:
    """Встроенный день name через импорт data-beeline с часами дня 08:00; возвращает id дня."""
    files = [("files", (name, b""))]
    started = client.post("/api/imports/data-beeline.scenario-json", files=files).raise_for_status().json()
    imported = finished(client, started, 120)
    if imported["state"] != "done":
        raise RuntimeError(f"import {name}: {imported['message']}")
    day_id = json.loads(imported["result"])["day_id"]
    clock = {"name": "kernel.clock", "request_id": f"budget-clock-{day_id}", "day_id": day_id}
    client.post("/api/commands", json=clock | {"args": {"at_s": MORNING_S}}).raise_for_status()
    return day_id


def compute_row(client: httpx.Client, name: str, day_id: str, budget: int, seed: int) -> dict:
    """Расчёт с нуля без plan_id с бюджетом budget; время от POST до done."""
    settings = {"kernel": {"time_limit_s": budget, "no_improve_s": budget, "seed": seed}}
    call = {"name": "kernel.compute", "day_id": day_id, "request_id": f"budget-{uuid.uuid4().hex}"}
    began = time.monotonic()
    started = client.post("/api/operations/kernel.compute", json=call | {"args": {"settings": settings}})
    done = finished(client, started.raise_for_status().json(), budget * 3 + 60)
    elapsed_s = time.monotonic() - began
    if done["state"] != "done":
        raise RuntimeError(f"compute {name} {budget} s: {done['state']} {done['message']}")
    plan_id = json.loads(done["result"])["plan_id"]
    view = client.post("/api/queries/kernel.plan", json={"day_id": day_id, "plan_id": plan_id}).raise_for_status()
    return build_row(name, budget, seed, elapsed_s, view.json())


def git(*command: str) -> str:
    """Вывод git в checkout этого инструмента."""
    return subprocess.run(["git", *command], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def write_env(path: Path, args: argparse.Namespace, client: httpx.Client) -> None:
    """env.txt: плагины сервера и, с пометкой client, коммит, правки, CPU и sha256 сценариев checkout инструмента."""
    plugins = client.get("/api/plugins").raise_for_status().json()
    listed = [f"{item['manifest']['id']}={'on' if item['enabled'] else 'off'}" for item in plugins]
    dirty = "yes" if git("status", "--porcelain") else "no"
    lines = [f"client commit: {git('rev-parse', 'HEAD')}", f"client dirty: {dirty}", f"env: {args.env}"]
    lines += [f"url: {args.url}", f"client cpus: {os.cpu_count()}"]
    lines += [f"budgets: {args.budgets}", f"seed: {args.seed}", f"plugins: {' '.join(listed)}"]
    for name in args.days:
        scenario = ROOT / "data" / "scenarios" / f"{name}.json"
        lines.append(f"client sha256 {scenario.name}: {hashlib.sha256(scenario.read_bytes()).hexdigest()}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_table(out: Path, rows: list[dict]) -> None:
    """budgets.json и budgets.csv; столбцы это объединение ключей строк в порядке появления."""
    (out / "budgets.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with (out / "budgets.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, columns, restval="")
        writer.writeheader()
        writer.writerows(rows)


def parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--days", required=True, type=lambda text: text.split(","))
    parser.add_argument("--budgets", default="20,60,120", type=lambda text: [int(item) for item in text.split(",")])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--env", required=True, choices=("docker", "host"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--throwaway-store", action="store_true", help="сервер запущен с пустым PLANNER_RUNTIME_DIR")
    args = parser.parse_args(argv)
    if not args.throwaway_store:
        parser.error("дни замеров остаются в хранилище сервера навсегда: нужен пустой PLANNER_RUNTIME_DIR")
    taken = [name for name in OUTPUTS if (args.out / name).exists()]
    if taken:
        parser.error(f"{args.out} уже хранит {', '.join(taken)}: прошлый замер не перезаписывается, нужна новая --out")
    return args


def main(argv: list[str] | None = None) -> None:
    args = parse(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    with httpx.Client(base_url=args.url, headers={"X-Session": "run-budgets"}, timeout=60) as client:
        write_env(args.out / "env.txt", args, client)
        for name in args.days:
            day_id = load_day(client, name)
            for budget in args.budgets:
                rows.append(compute_row(client, name, day_id, budget, args.seed))
                write_table(args.out, rows)
                print(rows[-1], flush=True)


if __name__ == "__main__":
    main()
