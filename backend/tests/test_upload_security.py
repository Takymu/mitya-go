import tempfile

import pytest

from planner.api import scenarios
from planner.ingest import beeline


@pytest.mark.parametrize("field", ["synthetic", "control"])
@pytest.mark.parametrize("path_kind", ["absolute", "traversal"])
def test_csv_upload_ignores_client_paths(tmp_path, monkeypatch, toy, field, path_kind):
    target = tmp_path / "existing.csv"
    target.write_bytes(b"keep")
    supplied = str(target) if path_kind == "absolute" else f"../{target.relative_to(tempfile.gettempdir()).as_posix()}"
    names = {"synthetic": "Восток Синтетические.csv", "control": "control.csv"}
    names[field] = supplied

    def load(synthetic, control, **kwargs):
        assert synthetic.parent == control.parent
        assert synthetic.name == "synthetic.csv"
        assert control.name == "control.csv"
        assert synthetic.read_bytes() == b"synthetic data"
        assert control.read_bytes() == b"control data"
        assert target.read_bytes() == b"keep"
        return toy

    monkeypatch.setattr(beeline, "load_region", load)
    assert scenarios._parse_csv_scenario(
        names["synthetic"], b"synthetic data", names["control"], b"control data"
    ) is toy
    assert target.read_bytes() == b"keep"


@pytest.mark.parametrize("spec", beeline.REGIONS)
def test_csv_upload_preserves_filename_region(monkeypatch, toy, spec):
    def load(synthetic, control, **kwargs):
        assert kwargs["spec"] == spec
        assert synthetic.name == "synthetic.csv"
        return toy

    monkeypatch.setattr(beeline, "load_region", load)
    assert scenarios._parse_csv_scenario(
        f"{spec.name} Синтетические.csv", b"data", "control.csv", None
    ) is toy


def test_csv_upload_keeps_district_region_fallback(monkeypatch, toy):
    def load(synthetic, control, **kwargs):
        assert kwargs["spec"] is None
        return toy

    monkeypatch.setattr(beeline, "load_region", load)
    assert scenarios._parse_csv_scenario("unknown.csv", b"data", "control.csv", None) is toy


@pytest.mark.parametrize("endpoint", ["/api/scenarios/upload", "/api/scenarios/upload/jobs"])
@pytest.mark.parametrize("declared", [True, False])
def test_upload_bounds_request_before_parsing(monkeypatch, endpoint, declared):
    import asyncio

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from planner.kernel.runtime import http

    monkeypatch.setattr(http, "MAX_UPLOAD_TOTAL", 160)
    local_app = FastAPI()
    local_app.include_router(scenarios.router)

    async def request():
        async def body():
            yield b'--test\r\nContent-Disposition: form-data; name="synthetic"; filename="a.csv"\r\n\r\n' + b"x" * 64
            yield b"x" * 64

        headers = {"Content-Type": "multipart/form-data; boundary=test"}
        if declared:
            headers["Content-Length"] = "256"
        async with AsyncClient(transport=ASGITransport(app=local_app), base_url="http://test") as client:
            return await client.post(endpoint, content=body(), headers=headers)

    response = asyncio.run(request())
    assert response.status_code == 413, response.text


@pytest.mark.parametrize("field", ["synthetic", "control"])
def test_upload_bounds_each_file_read(monkeypatch, field):
    import asyncio
    from io import BytesIO

    from fastapi import HTTPException, UploadFile

    from planner.kernel.runtime import http

    monkeypatch.setattr(http, "MAX_UPLOAD_BYTES", 4)
    synthetic = UploadFile(BytesIO(b"12345" if field == "synthetic" else b"1234"), filename="unknown.csv")
    control = UploadFile(BytesIO(b"12345"), filename="control.csv") if field == "control" else None
    with pytest.raises(HTTPException) as error:
        asyncio.run(scenarios._read_upload(synthetic, control))
    assert error.value.status_code == 413
    assert synthetic.file.tell() <= 5
    if control:
        assert control.file.tell() == 5


@pytest.mark.parametrize("extension", ["csv", "json"])
@pytest.mark.parametrize("background", [False, True])
def test_upload_processing_runs_off_event_loop(monkeypatch, toy, extension, background):
    import asyncio
    import threading
    from io import BytesIO

    from fastapi import UploadFile

    loop_thread = threading.get_ident()
    parsed = []
    finished = []

    def parse(*args):
        parsed.append(threading.get_ident())
        return toy

    def finish(*args):
        finished.append(threading.get_ident())
        return toy

    monkeypatch.setattr(scenarios, "_parse_csv_scenario", parse)
    monkeypatch.setattr(scenarios, "_parse_json_scenario", parse)
    monkeypatch.setattr(scenarios, "_finish_upload", finish)
    monkeypatch.setattr(scenarios.jobs, "submit", lambda work: "job-id")
    file = UploadFile(BytesIO(b"data"), filename=f"upload.{extension}")
    endpoint = scenarios.upload_scenario_job if background else scenarios.upload_scenario
    asyncio.run(endpoint(file))
    assert parsed and parsed[0] != loop_thread
    if not background:
        assert finished and finished[0] != loop_thread


def test_simultaneous_uploads_keep_separate_scenarios(monkeypatch, tmp_path, toy):
    import threading

    first_import = threading.Event()
    second_import = threading.Event()
    release_first = threading.Event()
    second_started = threading.Event()
    failures = []
    imported = []
    monkeypatch.setattr(scenarios.scenario_store, "SCENARIOS_DIR", tmp_path)

    def import_scenario(scenario):
        imported.append(scenario.id)
        if len(imported) == 1:
            first_import.set()
            assert release_first.wait(2)
        else:
            second_import.set()

    def save(scenario, second=False):
        if second:
            second_started.set()
        try:
            scenarios._save_upload(scenario)
        except Exception as error:
            failures.append(error)

    monkeypatch.setattr(scenarios.kernel, "import_scenario", import_scenario)
    first = threading.Thread(target=save, args=(toy.model_copy(deep=True),))
    second = threading.Thread(target=save, args=(toy.model_copy(deep=True), True))
    first.start()
    try:
        assert first_import.wait(2)
        second.start()
        assert second_started.wait(2)
        assert not second_import.wait(0.1)
    finally:
        release_first.set()
        first.join(2)
        if second.ident is not None:
            second.join(2)
    assert not first.is_alive() and not second.is_alive()
    assert not failures
    assert imported == ["toy", "toy-2"]
    assert sorted(path.stem for path in tmp_path.glob("*.json")) == ["toy", "toy-2"]


@pytest.mark.parametrize("raw", [b"{}", b'{"name":"private-string","orders":[{}]}', b"\xff"])
def test_json_upload_errors_are_localized(raw):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        scenarios._parse_json_scenario(raw)
    detail = error.value.detail
    assert error.value.status_code == 422
    assert "сценария" in detail or "JSON" in detail
    assert "validation error" not in detail
    assert "input_value" not in detail
    assert "private-string" not in detail
    assert "codec" not in detail
    if raw == b"{}":
        assert "название" in detail and "офис" in detail


def test_csv_upload_errors_hide_server_paths():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        scenarios._parse_csv_scenario("Восток.csv", b"", "control.csv", None)
    assert error.value.status_code == 422
    assert "/tmp/" not in error.value.detail
    assert "synthetic.csv" in error.value.detail


def test_csv_upload_errors_name_actual_required_column():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        scenarios._parse_csv_scenario("Восток.csv", "№;Адрес\n1;Улица".encode(), "control.csv", None)
    assert "Тип заявки BK" in error.value.detail
    assert "work_type" not in error.value.detail


def test_csv_upload_value_errors_are_safe(monkeypatch):
    from fastapi import HTTPException

    def fail(*args, **kwargs):
        raise ValueError("private-string")

    monkeypatch.setattr(beeline, "load_region", fail)
    with pytest.raises(HTTPException) as error:
        scenarios._parse_csv_scenario("Восток.csv", b"data", "control.csv", None)
    assert error.value.status_code == 422
    assert "private-string" not in error.value.detail


@pytest.mark.parametrize("stage", ["geocode", "kernel"])
def test_upload_internal_errors_are_safe(monkeypatch, toy, stage):
    from types import SimpleNamespace

    from fastapi import HTTPException

    def fail(*args, **kwargs):
        error_type = scenarios.geocode_module.GeocodeError if stage == "geocode" else RuntimeError
        raise error_type("https://user:private-string@example.test/tmp/internal")

    if stage == "geocode":
        monkeypatch.setattr(scenarios.geocode_module, "Cache", lambda: SimpleNamespace(save=lambda: None))
        monkeypatch.setattr(scenarios.geocode_module, "Providers", lambda: None)
        monkeypatch.setattr(scenarios.geocode_module, "Districts", lambda: None)
        monkeypatch.setattr(scenarios.geocode_module, "apply_to_scenario", fail)
        work = scenarios._geocode
    else:
        monkeypatch.setattr(scenarios.scenario_store, "free_id", lambda value: value)
        monkeypatch.setattr(scenarios.kernel, "import_scenario", fail)
        work = scenarios._save_upload
    with pytest.raises(HTTPException) as error:
        work(toy)
    assert error.value.status_code == 422
    assert "private-string" not in error.value.detail
    assert "python -m" not in error.value.detail
    assert "http" not in error.value.detail


def test_upload_background_storage_errors_hide_server_paths():
    from planner.api.jobs import PlanningJob

    def fail(progress):
        raise OSError("Не удалось сохранить /tmp/private-string/scenario.json")

    job = PlanningJob()
    job.run(fail)
    event = next(job.stream())
    assert "event: error" in event
    assert "private-string" not in event
    assert "Не удалось прочитать или сохранить данные на диске" in event
