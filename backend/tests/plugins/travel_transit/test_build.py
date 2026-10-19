import ast
import errno
import gzip
import re
import sys
import tomllib
from pathlib import Path

import pytest
from planner.plugins.travel_transit import network
from planner.transit import build

from tests.plugins.travel_transit.world import write

ROOT = Path(__file__).parents[4]


def contents(folder):
    return {name: (folder / name).read_bytes() for name in network.FILES}


def test_a_build_that_fails_on_ground_data_keeps_both_previous_files(tmp_path, monkeypatch):
    out = write(tmp_path / "out")
    before = contents(out)
    monkeypatch.setattr(build, "metro", lambda path, day: {"lines": {}, "stations": [], "patterns": []})

    with pytest.raises(StopIteration):
        build.main(["--metro", "gtfs.zip", "--ground", str(tmp_path), "--date", "2026-08-17", "--out", str(out)])

    assert contents(out) == before


def test_an_interrupted_write_keeps_the_previous_file(tmp_path, monkeypatch):
    out = write(tmp_path / "out")
    before = contents(out)

    def full_disk(self, data):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(gzip.GzipFile, "write", full_disk)
    with pytest.raises(OSError):
        build.write(out / "metro.json.gz", {"lines": {}})

    assert contents(out) == before


def imported_packages(source):
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            yield node.module.split(".")[0]


def test_the_plugin_and_its_data_build_declare_every_package_they_import():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = {re.match(r"[\w.-]+", requirement).group() for requirement in project["dependencies"]}
    sources = [*(ROOT / "backend/planner/plugins/travel_transit").glob("*.py"), ROOT / "backend/planner/transit/build.py"]

    imported = {package for source in sources for package in imported_packages(source)}

    assert imported - set(sys.stdlib_module_names) - {"planner", "__future__"} <= declared
