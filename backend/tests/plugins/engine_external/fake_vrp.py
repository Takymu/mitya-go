"""Поддельный внешний решатель: экземпляр словаря из --instance, ход в stdout, итог в --out; режим первым аргументом."""

import itertools
import json
import os
import signal
import sys
import time
from pathlib import Path

HUGE = 1 << 40


def greedy(instance):
    """Каждая заявка первому маршруту из allowed, по порядку заявок."""
    routes = {route["id"]: [] for route in instance["routes"]}
    for order in instance["orders"]:
        allowed = order.get("allowed", list(routes))
        if allowed:
            routes[allowed[0]].append(order["id"])
    return routes


def answer(instance, mode, threads=1):
    """Ответ в форме Solution; stats повторяют потоки и бюджет, которые решатель получил."""
    routes = greedy(instance)
    if mode in ("stranger", "late"):
        routes[next(iter(routes))].append("stranger")
    stats = {
        "threads": threads,
        "failed_islands": threads if mode == "islands" else 0,
        "time_limit_s": instance["search"]["time_limit_s"],
    }
    return {"version": 1, "instance_id": instance["id"], "routes": routes, "stats": stats}


def main(mode, *args):
    """Режим: greedy, stranger, late, islands, silent, exit, wait, stuck (не слышит SIGTERM), cut, flood, huge, loud."""
    value = dict(itertools.pairwise(args))
    instance = json.loads(Path(value["--instance"]).read_text(encoding="utf-8"))
    threads = int(value["--threads"])
    found = json.dumps(answer(instance, mode, threads))
    shown = json.dumps(answer(instance, "greedy", threads)) if mode == "late" else found

    def finish(*_):
        Path(value["--out"]).write_text(found, encoding="utf-8")
        if mode == "huge":
            os.truncate(value["--out"], HUGE)
        print("summary assigned", flush=True)
        sys.exit(0)

    if mode == "loud":
        os.lseek(sys.stderr.fileno(), HUGE, os.SEEK_SET)
    if mode in ("exit", "loud"):
        print("boom", file=sys.stderr)
        sys.exit(3)
    if mode == "flood":
        print("{" + "a" * (17 << 20), end="", flush=True)
        time.sleep(60)
    signal.signal(signal.SIGTERM, signal.SIG_IGN if mode in ("stuck", "cut") else finish)
    print(shown, flush=True)
    if mode == "cut":
        print(found[: len(found) // 2], end="", flush=True)
    if mode == "silent":
        return
    if mode in ("wait", "stuck", "cut"):
        time.sleep(60)
    finish()


if __name__ == "__main__":
    main(*sys.argv[1:])
