import pytest

from tests.kernel.runtime.world import World


@pytest.fixture
def world(monkeypatch):
    return World().patch(monkeypatch)
