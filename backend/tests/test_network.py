import socket

import httpx
import pytest

from tests.conftest import offline


def test_a_test_cannot_reach_a_server_on_the_internet():
    with pytest.raises(httpx.ConnectError):
        httpx.get("https://router.project-osrm.org/nearest/v1/driving/37.6,55.75", timeout=5)


def test_a_test_cannot_reach_the_internet_through_a_local_proxy(monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as proxy:
        monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.getsockname()[1]}")
        offline(monkeypatch)

        with pytest.raises(httpx.ConnectError):
            httpx.get("https://router.project-osrm.org/nearest/v1/driving/37.6,55.75", timeout=1)
