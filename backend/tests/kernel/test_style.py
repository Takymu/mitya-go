import ast
import shutil
import subprocess
from pathlib import Path

import pytest

BACKEND = Path(__file__).parents[2]
ROOT = BACKEND.parent
SCANNED = [BACKEND / "planner" / "kernel", BACKEND / "planner" / "plugins"]
ALLOWED_BASES = {"Protocol", "Enum", "StrEnum", "IntEnum", "BaseModel"}


def base_name(node):
    if isinstance(node, ast.Subscript):
        return base_name(node.value)
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def root_name(node):
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else ""


def is_unfrozen_dataclass(decorator):
    call = decorator if isinstance(decorator, ast.Call) else None
    if base_name(call.func if call else decorator) != "dataclass":
        return False
    frozen = [k.value for k in call.keywords if k.arg == "frozen"] if call else []
    return not (frozen and isinstance(frozen[0], ast.Constant) and frozen[0].value is True)


def imported_names(node, package):
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    base = node.module or ""
    if node.level:
        kept = package[: len(package) - node.level + 1]
        base = ".".join(kept + ([node.module] if node.module else []))
    return [base] + [f"{base}.{alias.name}" for alias in node.names]


def forbidden_import(name, own):
    allowed = ("planner.kernel", own) if own else ("planner.kernel",)
    if name != "planner" and name.startswith("planner"):
        private = any(part.startswith("_") for part in name.split("."))
        return private or not any(name == a or name.startswith(a + ".") for a in allowed)
    return False


def problems(source, package, own_plugin=""):
    found = []
    for node in ast.walk(ast.parse(source)):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.ClassDef):
            found += [f"{line}: base {base_name(b)}" for b in node.bases if base_name(b) not in ALLOWED_BASES]
            found += [f"{line}: unfrozen dataclass" for d in node.decorator_list if is_unfrozen_dataclass(d)]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            names = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
            names |= {a.arg for a in (args.vararg, args.kwarg) if a}
            names -= {"self", "cls"}
            for inner in ast.walk(node):
                targets = getattr(inner, "targets", [getattr(inner, "target", None)])
                for target in targets:
                    if isinstance(target, (ast.Attribute, ast.Subscript)) and root_name(target) in names:
                        found.append(f"{inner.lineno}: mutates parameter {root_name(target)}")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            found += [f"{line}: import {n}" for n in imported_names(node, package) if forbidden_import(n, own_plugin)]
    return found


def scan():
    found = []
    for directory in SCANNED:
        for path in sorted(directory.rglob("*.py")):
            relative = path.relative_to(BACKEND).with_suffix("")
            parts = list(relative.parts)
            own = ".".join(parts[:3]) if parts[:2] == ["planner", "plugins"] else ""
            found += [f"{path.relative_to(ROOT)}:{p}" for p in problems(path.read_text(), parts[:-1], own)]
    return found


def test_kernel_and_plugins_follow_the_style():
    assert scan() == []


@pytest.mark.parametrize(
    "source",
    [
        "class A(Base): pass",
        "from dataclasses import dataclass\n@dataclass\nclass A: x: int",
        "from dataclasses import dataclass\n@dataclass(frozen=False)\nclass A: x: int",
        "def f(record):\n    record.x = 1",
        "def f(items):\n    items['k'] = 1",
        "def f(a):\n    a.b.c += 1",
        "import planner.core.solver",
        "from planner.api import app",
        "from planner import ingest",
        "from planner.plugins.other import MANIFEST",
        "from planner.kernel._private import x",
        "from ...core import solver",
    ],
)
def test_style_scanner_catches_violations(source):
    assert problems(source, ["planner", "plugins", "mine"], "planner.plugins.mine")


@pytest.mark.parametrize(
    "source",
    [
        "class A(Protocol): pass",
        "class A(BaseModel): pass",
        "from dataclasses import dataclass\n@dataclass(frozen=True)\nclass A: x: int",
        "def f(a):\n    local = {}\n    local['k'] = a",
        "from planner.kernel.api import PluginApi",
        "from planner import kernel",
        "from . import records",
        "from .systems import run",
    ],
)
def test_style_scanner_accepts_allowed_code(source):
    assert problems(source, ["planner", "plugins", "mine"], "planner.plugins.mine") == []


def test_architecture_check_passes():
    if shutil.which("archgraph") is None or shutil.which("gitnexus") is None:
        pytest.skip("archgraph or gitnexus is not installed")
    result = subprocess.run(["archgraph", "check", "--reindex"], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
