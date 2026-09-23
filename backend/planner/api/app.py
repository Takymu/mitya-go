"""HTTP API сервиса планирования (DESIGN.md §13).

Все тексты ошибок — по-русски: их показывает диспетчеру интерфейс,
а не разработчик читает в логе.

API ядра не знает о предметных областях. То, что есть только у некоторых
из них, — сопоставление с фактом, настраиваемое число исполнителей,
выгрузка в формате заказчика, загрузка исходных файлов — ядро спрашивает
через необязательные хуки плагина (docs/REFACTORING.md §3.8). Хука нет —
возможности нет, и `/api/domains/{id}` так и сообщает интерфейсу.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Body, FastAPI, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from planner.core import baseline as baseline_module
from planner.core import explain as explain_module
from planner.core import geometry as geometry_module
from planner.core import metrics as metrics_module
from planner.core import replan as replan_module
from planner.core import registry, solver, travel
from planner.core.models import (
    Event,
    parse_event,
    Plan,
    PlanParams,
    ReasonCode,
    Scenario,
    Unassigned,
)
from planner.core.reasons import diagnose
from planner.core.texts import Texts
from planner.core.validate import Geo, StartState, best_insertion, evaluate, first_blocking_violation
from planner.infra import scenario_store
from planner.infra.paths import ROOT
from planner.infra.plan_store import PlanRecord, next_plan_id, store

app = FastAPI(
    title="Планирование выездных работ",
    description="Распределение заданий между исполнителями и маршруты с учётом окон",
    version="1.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ----------------------------------------------------------------- схемы


class ScenarioBrief(BaseModel):
    id: str
    domain: str
    name: str
    date: str
    jobs: int
    workers: int
    #: Наименьшее число исполнителей, которое можно запросить для сценария;
    #: None — предметная область не умеет менять состав.
    workers_min: int | None = None
    events: int
    base: str


class PlanRequest(BaseModel):
    scenario_id: str
    params: PlanParams = Field(default_factory=PlanParams)
    #: Сколько бригад вывести на смену. Эксперты (п.12) разрешили определять
    #: это самостоятельно, взяв контроль лишь как ориентир. None — оставить
    #: состав сценария (по числу бригад в контрольном распределении).
    worker_count: int | None = None


class MetricRowOut(BaseModel):
    key: str
    title: str
    ours: float
    baseline: float
    delta: float
    better: bool | None


class ControlReferenceOut(BaseModel):
    """Справочное сопоставление с фактическим ручным распределением."""

    available: bool
    summary: str = ""
    brigades: int = 0
    covered_jobs: int = 0
    late_starts: int = 0
    rows: list[dict] = Field(default_factory=list)


class PlanResponse(BaseModel):
    optimized: Plan
    baseline: Plan
    comparison: list[MetricRowOut]
    control: ControlReferenceOut
    scenario: Scenario


class ReplanResponse(BaseModel):
    plan: Plan
    diff: Any
    scenario: Scenario


class ManualRequest(BaseModel):
    job_id: str
    worker_id: str | None = None
    position: int | Literal["best"] = "best"


# ------------------------------------------------------------ вспомогательное


def _comparison(ours: Plan, base: Plan, texts: Texts) -> list[MetricRowOut]:
    return [
        MetricRowOut(
            key=row.key,
            title=row.title,
            ours=row.ours,
            baseline=row.baseline,
            delta=row.delta,
            better=row.better,
        )
        for row in metrics_module.compare(ours.metrics, base.metrics, texts)
    ]


def _control(scenario: Scenario, plan: Plan) -> ControlReferenceOut:
    """Сопоставление с фактом, если предметная область его умеет. Строго справочно."""
    hook = getattr(registry.resolve(scenario), "reference", None)
    data = hook(scenario, plan) if hook is not None else None
    if data is None:
        return ControlReferenceOut(available=False)
    return ControlReferenceOut(available=True, **data)


def _hook(scenario: Scenario, name: str):
    return getattr(registry.resolve(scenario), name, None)


def _record(plan_id: str) -> PlanRecord:
    try:
        return store.get(plan_id)
    except KeyError:
        raise HTTPException(404, f"План {plan_id} не найден. Постройте план заново.") from None


def _load_scenario(scenario_id: str) -> Scenario:
    try:
        return scenario_store.load(scenario_id)
    except FileNotFoundError:
        raise HTTPException(
            404,
            f"Сценарий «{scenario_id}» не найден. Доступные: "
            + ", ".join(s.id for s in scenario_store.load_all()),
        ) from None


# ----------------------------------------------------------------- сценарии


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "scenarios": len(scenario_store.load_all())}


@app.get("/api/scenarios", response_model=list[ScenarioBrief])
def list_scenarios() -> list[ScenarioBrief]:
    briefs = []
    for s in scenario_store.load_all():
        min_workers = _hook(s, "min_workers")
        briefs.append(
            ScenarioBrief(
                id=s.id,
                domain=s.domain,
                name=s.name,
                date=s.date,
                jobs=len(s.jobs),
                workers=len(s.workers),
                workers_min=min_workers(s) if min_workers else None,
                events=len(s.events),
                base=s.base.address,
            )
        )
    # Сценарии с заготовками событий — первыми: с них удобно начинать показ.
    briefs.sort(key=lambda b: (b.events == 0, b.domain, b.name))
    return briefs


@app.get("/api/scenarios/{scenario_id}", response_model=Scenario)
def get_scenario(scenario_id: str) -> Scenario:
    return _load_scenario(scenario_id)


def _domain_info(domain) -> dict:
    """Что интерфейсу нужно знать о предметной области."""
    from planner.core import texts as texts_module

    vocabulary = texts_module.for_domain(domain).vocabulary
    return {
        "id": domain.id,
        "title": domain.title,
        "vocabulary": {
            "job": vocabulary.job.__dict__,
            "worker": vocabulary.worker.__dict__,
            "shift": vocabulary.shift.__dict__,
            "resources": vocabulary.resources.__dict__,
            "base": vocabulary.base,
        },
        "modes": {mode: domain.travel.title(mode) for mode in domain.travel.profiles},
        "priority_classes": [
            {"code": c.code, "title": c.title, "asap": c.asap} for c in domain.priority.classes
        ],
        "travel_model": travel.describe(domain.travel),
        # Как рисовать эту область: чем красить, какие поля показывать,
        # как спрашивать событие. Ядро эти данные не толкует, а передаёт.
        "ui": getattr(domain, "ui", {}),
        "features": {
            name: getattr(domain, name, None) is not None
            for name in ("reference", "resize_workers", "export", "import_upload")
        },
    }


@app.get("/api/domains")
def list_domains() -> list[dict]:
    """Предметные области, которые нашло ядро."""
    return [_domain_info(domain) for _, domain in sorted(registry.all_domains().items())]


@app.get("/api/domains/{domain_id}")
def get_domain(domain_id: str) -> dict:
    try:
        return _domain_info(registry.get(domain_id))
    except registry.DomainError as exc:
        raise HTTPException(404, str(exc)) from None


@app.post("/api/scenarios/upload", response_model=Scenario)
async def upload_scenario(
    synthetic: UploadFile,
    control: UploadFile | None = None,
    seed: int = 42,
    domain: str = "",
) -> Scenario:
    """Загрузка своих данных: готовый JSON-сценарий любой предметной области
    либо исходные файлы в формате той области, что умеет их читать."""
    raw = await synthetic.read()
    name = synthetic.filename or "upload.csv"

    if name.lower().endswith(".json"):
        try:
            return Scenario.model_validate_json(raw.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(422, f"Не удалось разобрать JSON-сценарий: {exc}") from None

    try:
        target = registry.get(domain) if domain else registry.default()
    except registry.DomainError as exc:
        raise HTTPException(422, str(exc)) from None
    importer = getattr(target, "import_upload", None)
    if importer is None:
        raise HTTPException(
            422, f"Предметная область «{target.id}» принимает только JSON-сценарии"
        )
    try:
        scenario = importer(
            raw,
            name,
            await control.read() if control is not None else None,
            control.filename if control is not None else None,
            seed,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    scenario_store.save(scenario)
    return scenario


# -------------------------------------------------------------------- планы


@app.post("/api/plans", response_model=PlanResponse)
def create_plan(request: PlanRequest) -> PlanResponse:
    source = _load_scenario(request.scenario_id)
    working = source.model_copy(deep=True)

    if request.worker_count and request.worker_count != len(working.workers):
        resize = _hook(working, "resize_workers")
        if resize is None:
            raise HTTPException(
                422, "Предметная область сценария не умеет менять число исполнителей"
            )
        try:
            resize(working, request.worker_count)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    geo = Geo(working)

    plan_id = next_plan_id()
    optimized = solver.plan(working, geo, request.params, plan_id=plan_id)
    explain_module.attach(geo, optimized)
    base = baseline_module.plan(working, geo, plan_id=f"{plan_id}-base")

    store.put(PlanRecord(plan=optimized, scenario=working, baseline=base))
    return PlanResponse(
        optimized=optimized,
        baseline=base,
        comparison=_comparison(optimized, base, geo.texts),
        control=_control(working, optimized),
        scenario=working,
    )


@app.get("/api/plans/{plan_id}", response_model=PlanResponse)
def get_plan(plan_id: str) -> PlanResponse:
    record = _record(plan_id)
    base = record.baseline or baseline_module.plan(record.scenario, record.geo)
    return PlanResponse(
        optimized=record.plan,
        baseline=base,
        comparison=_comparison(record.plan, base, record.geo.texts),
        control=_control(record.scenario, record.plan),
        scenario=record.scenario,
    )


@app.post("/api/plans/{plan_id}/events", response_model=ReplanResponse)
def apply_event(plan_id: str, payload: Annotated[dict, Body()]) -> ReplanResponse:
    record = _record(plan_id)
    working = record.scenario.model_copy(deep=True)
    geo = Geo(working)
    # Новое задание разбирается моделью предметной области сценария: у заявки
    # билайна есть навык и требуемый транспорт, базовая модель их не знает.
    try:
        event = parse_event(payload, geo.domain.job_model)
    except ValidationError as exc:
        raise HTTPException(422, f"Не удалось разобрать событие: {exc}") from None
    new_id = next_plan_id()
    try:
        new_plan, diff = replan_module.replan(
            working, record.plan, event, geo, record.plan.params, plan_id=new_id
        )
    except replan_module.ReplanError as exc:
        raise HTTPException(409, str(exc)) from None

    store.put(
        PlanRecord(plan=new_plan, scenario=working, baseline=record.baseline, diff=diff)
    )
    return ReplanResponse(plan=new_plan, diff=diff, scenario=working)


@app.post("/api/plans/{plan_id}/manual", response_model=PlanResponse)
def manual_assign(plan_id: str, request: ManualRequest) -> PlanResponse:
    """Ручное переназначение заявки (DESIGN.md §11).

    Постановщик на сессии вопросов и ответов отдельно просил заложить
    возможность править распределение руками.
    """
    record = _record(plan_id)
    geo = record.geo
    if request.job_id not in geo.jobs:
        raise HTTPException(404, f"{geo.texts.job.gen.capitalize()} {request.job_id} нет в сценарии")

    assignment = {route.worker_id: list(route.job_ids) for route in record.plan.routes}
    for job_ids in assignment.values():
        if request.job_id in job_ids:
            job_ids.remove(request.job_id)

    if request.worker_id is not None:
        if request.worker_id not in geo.workers:
            raise HTTPException(
                404, f"{geo.texts.worker.gen.capitalize()} {request.worker_id} нет в сценарии"
            )
        worker = geo.workers[request.worker_id]
        current = assignment.setdefault(request.worker_id, [])

        if request.position == "best":
            found = best_insertion(geo, worker, current, request.job_id)
            if found is None:
                blocking = first_blocking_violation(geo, worker, current, request.job_id)
                raise HTTPException(
                    422,
                    blocking.text if blocking else
                    f"{worker.name} не может взять {geo.texts.job.acc} {request.job_id}",
                )
            current.insert(found[0], request.job_id)
        else:
            position = max(0, min(int(request.position), len(current)))
            current.insert(position, request.job_id)

    routes, violations = evaluate(geo, assignment)
    if violations:
        raise HTTPException(422, "; ".join(v.text for v in violations[:3]))

    assigned = {stop.job_id for route in routes for stop in route.stops}
    unassigned: list[Unassigned] = []
    for job in record.scenario.jobs:
        if job.id in assigned:
            continue
        if job.id == request.job_id and request.worker_id is None:
            unassigned.append(
                Unassigned(
                    job_id=job.id,
                    reason_code=ReasonCode.MANUAL,
                    reason=geo.texts.manual_removed(),
                    title=geo.texts.reason_title(ReasonCode.MANUAL.value),
                )
            )
        else:
            unassigned.append(diagnose(geo, job, routes))

    from planner.core.reasons import extra_workers_needed

    record.plan.routes = routes
    record.plan.unassigned = unassigned
    record.plan.metrics = metrics_module.compute(
        record.scenario, routes, unassigned, extra_workers_needed(geo, unassigned), geo.domain
    )
    explain_module.attach(geo, record.plan)
    store.put(record)

    base = record.baseline or baseline_module.plan(record.scenario, geo)
    return PlanResponse(
        optimized=record.plan,
        baseline=base,
        comparison=_comparison(record.plan, base, geo.texts),
        control=_control(record.scenario, record.plan),
        scenario=record.scenario,
    )


@app.get("/api/plans/{plan_id}/explain/{job_id}")
def explain_job(plan_id: str, job_id: str) -> dict:
    record = _record(plan_id)
    card = record.plan.explanations.get(job_id)
    if card is not None:
        return {"assigned": True, **card}
    for unassigned in record.plan.unassigned:
        if unassigned.job_id == job_id:
            return {
                "assigned": False,
                "job_id": job_id,
                "reason_code": unassigned.reason_code.value,
                "reason": unassigned.reason,
                "title": unassigned.title,
            }
    raise HTTPException(
        404, f"{record.geo.texts.job.gen.capitalize()} {job_id} нет в плане {plan_id}"
    )


@app.get("/api/plans/{plan_id}/geometry")
def plan_geometry(plan_id: str) -> dict:
    """Ломаные маршрутов по дорогам — только для отрисовки на карте.

    На расчёт не влияет: план уже построен офлайн-моделью. Если сервис
    маршрутизации недоступен, интерфейс рисует прямые отрезки.
    """
    record = _record(plan_id)
    geometry = geometry_module.build(record.geo, record.plan)
    return {
        "available": geometry.available,
        "source": geometry.source,
        "profile": geometry_module.PROFILE,
        "routes": geometry.routes,
        "errors": geometry.errors[:5],
    }


@app.get("/api/plans/{plan_id}/export")
def export_plan(plan_id: str) -> dict:
    """Результат в формате предметной области, если она его задала, иначе — план как есть."""
    record = _record(plan_id)
    export = getattr(record.geo.domain, "export", None)
    if export is not None:
        return export(record.plan, record.geo, record.baseline)
    return {
        "plan": record.plan.model_dump(mode="json"),
        "comparison": (
            [row.__dict__ for row in metrics_module.compare(
                record.plan.metrics, record.baseline.metrics, record.geo.texts
            )]
            if record.baseline
            else []
        ),
    }


# --------------------------------------------------------------- фронтенд

# На Windows таблица типов берётся из реестра, где «.js» нередко записан как
# text/plain. Браузер отказывается исполнять модуль с таким типом — страница
# открывается пустой, причём без ошибки в консоли. Задаём типы явно.
for _extension, _mime in {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}.items():
    mimetypes.add_type(_mime, _extension)

_FRONTEND = ROOT / "frontend" / "dist"
if _FRONTEND.is_dir():
    app.mount("/assets", StaticFiles(directory=_FRONTEND / "assets"), name="assets")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(_FRONTEND / "index.html")

    @app.get("/{path:path}")
    def spa(path: str) -> FileResponse:
        # Неизвестные адреса под /api должны оставаться ошибкой API, иначе
        # опечатка в запросе вернёт фронтенду страницу вместо понятного 404.
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, f"Нет такого метода API: /{path}")
        candidate = (_FRONTEND / path).resolve()
        if candidate.is_file() and candidate.is_relative_to(_FRONTEND.resolve()):
            return FileResponse(candidate)
        return FileResponse(_FRONTEND / "index.html")
