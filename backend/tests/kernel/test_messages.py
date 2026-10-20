import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

import planner.kernel
from planner.kernel.messages import Message, message

KERNEL_DIR = Path(planner.kernel.__file__).parent


def test_message_key_is_namespaced():
    expected = Message(key="start-home.no-home", params={"engineer": "E1", "namespace": "x"})

    assert message("start-home", "no-home", engineer="E1", namespace="x") == expected


@pytest.mark.parametrize("key", ["no-namespace", "Kernel.limit", "kernel.", "kernel limit"])
def test_malformed_message_key_is_rejected(key):
    with pytest.raises(ValidationError):
        Message(key=key)


def test_kernel_dictionaries_hold_exactly_the_kernel_messages():
    used = {
        key
        for path in KERNEL_DIR.rglob("*.py")
        for key in re.findall(r'message\(KERNEL, "([^"]+)"', path.read_text(encoding="utf-8"))
    }
    ru = json.loads((KERNEL_DIR / "i18n" / "ru.json").read_text(encoding="utf-8"))
    en = json.loads((KERNEL_DIR / "i18n" / "en.json").read_text(encoding="utf-8"))

    assert used
    assert set(ru) == set(en) == used


def test_list_parameter_reads_back_as_a_tuple():
    added = Message.model_validate_json('{"key": "engineer-app.change.added", "params": {"orders": ["a", "b"]}}')

    assert added.params == {"orders": ("a", "b")}
