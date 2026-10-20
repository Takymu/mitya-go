"""Проиграть повтор дня: `uv run python tools/play_replay.py URL --day DAY --replay replay.jsonl --speed 60`."""

from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path

import httpx

from planner.plugins.field_sim.replay_play import BATCH_S, TIMEOUT_S, play


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Проиграть JSONL повтора дня через HTTP API базы.")
    parser.add_argument("url", help="адрес сервера, например http://127.0.0.1:8000")
    parser.add_argument("--day", required=True, help="id дня")
    parser.add_argument("--replay", required=True, help="файл JSONL повтора")
    parser.add_argument("--speed", type=float, default=60.0, help="ускорение часов дня; 0 без ожидания")
    parser.add_argument("--batch", type=int, default=BATCH_S, help="секунд дня в одном запросе инженера, 30-120")
    args = parser.parse_args(argv)
    if args.speed < 0 or not 30 <= args.batch <= 120:
        print("ускорение не может быть отрицательным, пакет от 30 до 120 секунд", file=sys.stderr)
        return 2
    try:
        with httpx.Client(base_url=args.url.rstrip("/"), timeout=TIMEOUT_S) as client:
            played = play(client, args.day, Path(args.replay), args.speed, batch_s=args.batch)
    except KeyboardInterrupt as error:
        print("\nпроигрывание остановлено", *getattr(error, "__notes__", ()), file=sys.stderr)
        return 130
    except (ValueError, httpx.HTTPError) as error:
        print(f"повтор не проигран: {error}", *getattr(error, "__notes__", ()), file=sys.stderr)
        return 1
    print(
        f"проиграно: пакетов {played.batches}  отметок {played.points}  статусов {played.events}"
        f"  инженеров {played.engineers}  команд {played.commands}  запросов {played.requests}"
        f"  за {played.wall_s:.1f} с  наибольшее опоздание {played.late_s:.2f} с"
    )
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    sys.exit(main(sys.argv[1:]))
