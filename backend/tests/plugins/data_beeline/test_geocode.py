import json
import logging
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from planner.kernel.changes import Block
from planner.kernel.messages import message
from planner.kernel.records import Order
from planner.plugins.data_beeline import geocode
from planner.plugins.data_beeline.systems import import_beeline_csv

from tests.kernel.fakes import FakeView
from tests.plugins.data_beeline.test_beeline import OFFICE_ROW, export
from tests.plugins.data_beeline.test_scenario import DATA, VIEW, puts

ADDRESS = "Город Москва, ул.Новая, д. 5"
FILES = export(OFFICE_ROW, f"1;Ремонт;Повреждение кабеля;17.08.2026 10:00;17.08.2026 12:00;Кузьминки;{ADDRESS};Новая")
DADATA_KEY = "dadata-secret-123"
YANDEX_KEY = "yandex-secret-456"
NEAR = {"geo_lat": "55.7051", "geo_lon": "37.7701", "qc_geo": "0"}


@pytest.fixture
def requests(monkeypatch):
    """Запросы геокодеров к подменённому клиенту HTTP; ответы задаёт answers по хосту."""
    seen, answers = [], {}

    def handle(request):
        seen.append(request)
        return answers.get(request.url.host, lambda request: httpx.Response(404))(request)

    monkeypatch.setattr(geocode, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(geocode, "NOMINATIM_DELAY_S", 0)
    return SimpleNamespace(seen=seen, answers=answers)


def online(settings, cancel=None):
    """Вид импорта с настройками плагина и пустым ходом операции."""
    extra = {"cancel": cancel} if cancel else {}
    return FakeView(
        records=VIEW.records, day=VIEW.day, settings=settings, services={"report": lambda *args: None}, **extra
    )


def dadata(*suggestions):
    return lambda request: httpx.Response(200, json={"suggestions": [{"data": data} for data in suggestions]})


def the_order(changes):
    [order] = puts(changes, Order).values()
    return order


def test_without_keys_the_import_stays_offline(requests, tmp_path):
    order = the_order(import_beeline_csv(DATA, tmp_path, FILES, VIEW))

    assert order.fields["geocode_quality"] == "district"
    assert requests.seen == []
    assert not (tmp_path / "geocode.json").exists()


def test_an_address_out_of_the_cache_is_found_by_dadata_and_remembered(requests, tmp_path):
    requests.answers["suggestions.dadata.ru"] = dadata(NEAR)

    changes = import_beeline_csv(DATA, tmp_path, FILES, online({"dadata_key": DADATA_KEY}))
    requests.seen.clear()
    again = import_beeline_csv(DATA, tmp_path, FILES, VIEW)

    assert (the_order(changes).point.lat, the_order(changes).point.lon) == (55.7051, 37.7701)
    assert the_order(changes).fields["geocode_quality"] == "exact"
    assert the_order(again).point == the_order(changes).point and requests.seen == []
    assert json.loads((tmp_path / "geocode.json").read_text(encoding="utf-8"))[ADDRESS]["provider"] == "dadata"


def test_the_key_goes_only_into_the_provider_request(requests, tmp_path):
    requests.answers["suggestions.dadata.ru"] = dadata(NEAR)

    changes = import_beeline_csv(DATA, tmp_path, FILES, online({"dadata_key": DADATA_KEY}))

    assert {request.headers["Authorization"] for request in requests.seen} == {f"Token {DADATA_KEY}"}
    assert DADATA_KEY not in repr(changes)
    assert DADATA_KEY not in (tmp_path / "geocode.json").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "answer",
    [
        dadata({"geo_lat": "43.60", "geo_lon": "39.73", "qc_geo": "0"}),
        dadata({"geo_lat": "55.70", "geo_lon": "37.77", "qc_geo": "4"}),
        lambda request: httpx.Response(500, text=DADATA_KEY),
    ],
    ids=["outside-moscow", "too-rough", "server-error"],
)
def test_an_implausible_or_failed_answer_falls_back_to_the_district(requests, tmp_path, answer):
    requests.answers["suggestions.dadata.ru"] = answer

    order = the_order(import_beeline_csv(DATA, tmp_path, FILES, online({"dadata_key": DADATA_KEY})))

    assert order.fields["geocode_quality"] == "district"
    assert not (tmp_path / "geocode.json").exists()


def test_free_providers_run_only_when_the_deployer_lists_them(requests, tmp_path):
    requests.answers["nominatim.openstreetmap.org"] = lambda request: httpx.Response(200, json=[])
    requests.answers["photon.komoot.io"] = lambda request: httpx.Response(
        200,
        json={"features": [{"geometry": {"coordinates": [37.7702, 55.7052]}, "properties": {"housenumber": "5"}}]},
    )

    order = the_order(import_beeline_csv(DATA, tmp_path, FILES, online({"geocoders": ["nominatim", "photon"]})))

    assert [request.url.host for request in requests.seen] == ["nominatim.openstreetmap.org", "photon.komoot.io"]
    assert (order.point.lat, order.point.lon, order.fields["geocode_quality"]) == (55.7052, 37.7702, "exact")


def test_a_cancelled_import_stops_before_the_next_request(requests, tmp_path):
    stop = threading.Event()
    stop.set()

    answer = import_beeline_csv(DATA, tmp_path, FILES, online({"dadata_key": DADATA_KEY}, cancel=stop))

    assert answer == Block(message("kernel", "cancelled")) and requests.seen == []


def test_parallel_imports_keep_every_learned_address_in_the_cache(tmp_path):
    path = tmp_path / "geocode.json"
    geocode.save_cache(path, {f"дом {number}": geocode.Located(55.7, 37.7, "exact") for number in range(2000)})
    failures = []

    def save(address, start):
        start.wait()
        try:
            geocode.save_cache(path, {address: geocode.Located(55.7, 37.7, "exact")})
        except OSError as error:
            failures.append(error)

    for round_number in range(20):
        start = threading.Barrier(2)
        threads = [threading.Thread(target=save, args=(f"{side} {round_number}", start)) for side in "AB"]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    assert failures == []
    assert {f"{side} {number}" for side in "AB" for number in range(20)} <= set(geocode.load_cache(path))


def test_a_broken_cache_file_does_not_stop_the_import(requests, tmp_path):
    (tmp_path / "geocode.json").write_text('{"дом": {"lat": 55.7, "lo', encoding="utf-8")
    requests.answers["suggestions.dadata.ru"] = dadata(NEAR)

    order = the_order(import_beeline_csv(DATA, tmp_path, FILES, online({"dadata_key": DADATA_KEY})))

    assert order.fields["geocode_quality"] == "exact"
    assert set(geocode.load_cache(tmp_path / "geocode.json")) == {ADDRESS}


def test_a_cache_that_cannot_be_written_does_not_stop_the_import(requests, tmp_path):
    (tmp_path / "taken").write_text("", encoding="utf-8")
    requests.answers["suggestions.dadata.ru"] = dadata(NEAR)

    order = the_order(import_beeline_csv(DATA, tmp_path / "taken", FILES, online({"dadata_key": DADATA_KEY})))

    assert order.fields["geocode_quality"] == "exact"


def test_a_cached_point_far_from_the_office_and_district_is_not_trusted(requests, tmp_path):
    far = {ADDRESS: {"lat": 56.35, "lon": 37.52, "quality": "exact", "provider": "dadata"}}
    (tmp_path / "geocode.json").write_text(json.dumps(far, ensure_ascii=False), encoding="utf-8")

    order = the_order(import_beeline_csv(DATA, tmp_path, FILES, VIEW))

    assert order.fields["geocode_quality"] == "district" and order.point.lat < 56


def test_an_online_correction_replaces_a_rejected_cache_entry_for_offline_imports(requests, tmp_path):
    path = tmp_path / "geocode.json"
    geocode.save_cache(path, {ADDRESS: geocode.Located(56.35, 37.52, "exact", "dadata")})
    requests.answers["suggestions.dadata.ru"] = dadata(NEAR)

    corrected = the_order(import_beeline_csv(DATA, tmp_path, FILES, online({"dadata_key": DADATA_KEY})))
    requests.seen.clear()
    offline = the_order(import_beeline_csv(DATA, tmp_path, FILES, VIEW))

    assert corrected.fields["geocode_quality"] == "exact"
    assert offline.point == corrected.point
    assert offline.fields["geocode_quality"] == "exact"
    assert requests.seen == []


def test_an_import_asks_the_network_for_at_most_max_lookups_addresses(requests, tmp_path, monkeypatch):
    monkeypatch.setattr(geocode, "MAX_LOOKUPS", 1)
    requests.answers["suggestions.dadata.ru"] = dadata(NEAR)
    rows = [
        f"{number};Ремонт;Повреждение кабеля;17.08.2026 10:00;17.08.2026 12:00;Кузьминки;{ADDRESS}, кв. {number}"
        for number in (1, 2)
    ]

    changes = import_beeline_csv(DATA, tmp_path, export(OFFICE_ROW, *rows), online({"dadata_key": DADATA_KEY}))

    assert [order.fields["geocode_quality"] for order in puts(changes, Order).values()] == ["exact", "district"]
    assert len(requests.seen) == 1


def test_parallel_imports_keep_the_nominatim_pause_between_their_requests(requests, monkeypatch):
    monkeypatch.setattr(geocode, "NOMINATIM_DELAY_S", 0.1)
    sent = []

    def answer(request):
        sent.append(time.monotonic())
        return httpx.Response(200, json=[])

    requests.answers["nominatim.openstreetmap.org"] = answer
    finders = [geocode.Online(geocode.http_client(), ("nominatim",), "", "").find for _ in range(2)]
    lookups = [threading.Thread(target=find, args=(ADDRESS, None, None)) for find in finders]
    for lookup in lookups:
        lookup.start()
    for lookup in lookups:
        lookup.join()

    assert len(sent) == 4
    assert min(later - earlier for earlier, later in zip(sorted(sent), sorted(sent)[1:])) >= 0.1


def test_the_yandex_key_does_not_reach_the_log(requests, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    requests.answers["geocode-maps.yandex.ru"] = lambda request: httpx.Response(
        200, json={"response": {"GeoObjectCollection": {"featureMember": []}}}
    )

    import_beeline_csv(DATA, tmp_path, FILES, online({"yandex_key": YANDEX_KEY}))

    assert [request.url.params["apikey"] for request in requests.seen] == [YANDEX_KEY]
    assert YANDEX_KEY not in caplog.text
