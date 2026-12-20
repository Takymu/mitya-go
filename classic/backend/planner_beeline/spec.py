"""Описание билайна без кода — `domain.yaml` рядом с этим файлом."""

from __future__ import annotations

from pathlib import Path

from planner_generic import load_spec

SPEC = load_spec(Path(__file__).with_name("domain.yaml"))
