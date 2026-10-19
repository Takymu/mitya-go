import httpx
import pytest


def test_a_test_cannot_reach_a_server_on_the_internet():
    with pytest.raises(httpx.ConnectError):
        httpx.get("https://router.project-osrm.org/nearest/v1/driving/37.6,55.75", timeout=5)
