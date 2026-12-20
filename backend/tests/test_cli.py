"""Командная строка сервиса."""

from __future__ import annotations

import pytest

from planner import cli


def test_plan_for_an_unknown_region_fails_loudly():
    """Раньше команда молча ничего не печатала и завершалась с кодом 0."""
    with pytest.raises(SystemExit) as failure:
        cli.main(["plan", "--region", "no-such-region"])
    assert "no-such-region" in str(failure.value.code)


def test_warm_shapes_reports_missing_lines_and_size(monkeypatch, tmp_path, capsys):
    from planner import warm_shapes

    calls = []
    monkeypatch.setattr(warm_shapes, "warm", lambda *args: calls.append(args) or {
        "missing_legs": 2, "failed_days": [], "bytes": 1234,
    })

    result = cli.main(["warm-shapes", "--day", "demo", "--output", str(tmp_path)])

    assert result == 1 and calls == [(tmp_path, ["demo"], 20)]
    output = capsys.readouterr().out
    assert "missing_legs: 2" in output and "failed_days[0]:" in output


def test_warm_shapes_rejects_unknown_days_before_loading_runtime(monkeypatch, capsys):
    from planner import warm_shapes

    monkeypatch.setattr(warm_shapes, "_runtime", lambda *args: pytest.fail("runtime must not load"))

    assert cli.main(["warm-shapes", "--day", "missing-day"]) == 1
    assert "missing-day" in capsys.readouterr().out


def test_warm_shapes_rejects_invalid_budget(capsys):
    assert cli.main(["warm-shapes", "--time-limit", "0"]) == 2
    assert "--time-limit" in capsys.readouterr().out
