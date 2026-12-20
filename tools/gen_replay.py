"""Собрать повтор дня: `uv run python tools/gen_replay.py URL --day DAY --plan selected --seed 1 --script demo --out replay.jsonl`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

from planner.plugins.field_sim.replay_gen import check_clean, generate, parse_incidents, read_day

DAY_S = 24 * 3600


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Собрать JSONL повтора дня из плана на работающем сервере.")
    parser.add_argument("url", help="адрес сервера, например http://127.0.0.1:8000")
    parser.add_argument("--day", required=True, help="id дня")
    parser.add_argument("--plan", default="selected", help="id плана или selected")
    parser.add_argument("--seed", type=int, default=0, help="seed шума и происшествий")
    parser.add_argument("--script", default="demo", help="demo, none, all или виды через запятую")
    parser.add_argument("--incident", action="append", default=[], help="вид происшествия; можно повторить")
    parser.add_argument("--out", help="файл JSONL; по умолчанию <день>-replay.jsonl")
    args = parser.parse_args(argv)
    try:
        script = ",".join(args.incident) if args.incident else args.script
        incidents = parse_incidents(script)
        with httpx.Client(base_url=args.url.rstrip("/"), timeout=10.0) as client:
            plan = query(client, "kernel.plan", args.day, args.plan)
            paths = query(client, "kernel.paths", args.day, args.plan)
            today = query(client, "kernel.day", args.day, "selected", at_s=DAY_S - 1)
        day = read_day(plan, paths)
        replay = generate(day, args.seed, incidents)
        check_clean(plan, today, min(line.at_s for line in replay.lines))
        out = Path(args.out or f"{args.day}-replay.jsonl")
        out.write_text(replay.to_jsonl(), encoding="utf-8")
    except (ValueError, httpx.HTTPError) as error:
        print(f"повтор не собран: {error}", file=sys.stderr)
        return 1
    print(f"повтор: {out}  пакетов {len(replay.lines)}  инженеров {len(day.engineers)}  сценарий {script}")
    return 0


def query(client: httpx.Client, name: str, day_id: str, plan: str, **extra: int) -> dict:
    body = {"day_id": day_id, **extra}
    if plan != "selected":
        body["plan_id"] = plan
    answer = client.post(f"/api/queries/{name}", json=body)
    if answer.status_code >= 500:
        answer = client.post(f"/api/queries/{name}", json=body)
    if answer.status_code != 200:
        raise ValueError(f"{name}: HTTP {answer.status_code}")
    return answer.json()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
