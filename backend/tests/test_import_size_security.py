import pytest

from planner.ingest import beeline as legacy_beeline
from planner.ingest import engineers
from planner.plugins.data_beeline import beeline


def test_legacy_resize_rejects_excessive_engineers(monkeypatch, toy):
    monkeypatch.setattr(engineers, "generate", lambda *args: pytest.fail("generation started"))
    with pytest.raises(engineers.InvariantError, match="200"):
        engineers.resize(toy, 201, region_id="vostok")


def test_legacy_csv_rejects_excessive_orders_before_parsing(monkeypatch, tmp_path):
    header = list(beeline.COLUMNS.values())
    rows = [[str(number)] + [""] * (len(header) - 1) for number in range(1001)]
    monkeypatch.setattr(legacy_beeline, "_read_rows", lambda *args: (header, rows))
    monkeypatch.setattr(legacy_beeline, "_parse_order", lambda *args: pytest.fail("row parsing started"))
    with pytest.raises(legacy_beeline.IngestError, match="1000"):
        legacy_beeline.load_region(tmp_path / "Восток.csv")
