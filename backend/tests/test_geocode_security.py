"""Геокодер не сохраняет ключи доступа в диагностике."""

import httpx
import pytest

from planner.ingest import geocode
from planner.ingest.address import normalize


@pytest.mark.parametrize("failure", ["status", "transport", "parse"])
def test_yandex_errors_keep_provider_type_and_status_without_request_url(monkeypatch, failure):
    monkeypatch.setattr(geocode, "read_secret", lambda *args: "placeholder-secret")

    def respond(request):
        if failure == "transport":
            raise httpx.ConnectError(f"failed {request.url}", request=request)
        if failure == "parse":
            raise ValueError(f"bad payload from {request.url}")
        return httpx.Response(403, request=request)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        providers = geocode.Providers(client)
        result = providers.yandex(normalize("Город Москва, ул.Окская, д. 32"))

    assert result is None
    expected = {
        "status": "yandex: HTTPStatusError: HTTP 403",
        "transport": "yandex: ConnectError",
        "parse": "yandex: ValueError",
    }
    assert providers.errors == [expected[failure]]
    assert "placeholder-secret" not in " ".join(providers.errors)
    assert "apikey" not in " ".join(providers.errors)
    assert "https://" not in " ".join(providers.errors)
