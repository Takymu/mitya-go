import json
from pathlib import Path

from planner.core.models import GeocodeQuality
from planner.ingest.geocode import Cache, GeoResult


def test_stale_cache_saves_merge_only_changed_addresses(tmp_path):
    path = tmp_path / "geocode.json"
    original = GeoResult(55.7, 37.6, GeocodeQuality.EXACT, "test", "1")
    corrected = GeoResult(55.71, 37.61, GeocodeQuality.EXACT, "test", "1")
    initial = Cache(path)
    initial.put("shared", original)
    initial.save()
    first, second = Cache(path), Cache(path)
    first.put("a", original)
    first.put("shared", corrected)
    first.save()
    second.put("b", original)
    second.save()
    first.save()

    saved = Cache(path)
    assert saved.get("a") == saved.get("b") == original
    assert saved.get("shared") == corrected


def test_readers_never_see_a_partially_written_cache(tmp_path, monkeypatch):
    path = tmp_path / "geocode.json"
    result = GeoResult(55.7, 37.6, GeocodeQuality.EXACT, "test", "1")
    cache = Cache(path)
    cache.put("existing", result)
    cache.save()
    cache.put("new", result)
    write = Path.write_text
    observed = []

    def interrupted_write(target, text, *args, **kwargs):
        with target.open("w", encoding="utf-8") as handle:
            handle.write(text[: len(text) // 2])
            handle.flush()
            observed.append(Cache(path).get("existing"))
        return write(target, text, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", interrupted_write)
    cache.save()

    assert observed == [result]
    assert set(json.loads(path.read_text())) == {"existing", "new"}
