from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field, ValidationError

from .imports import LIMIT, example, parse
from .models import Day
from .planning import Planner
from .service import Conflict, Store, command, view

router = APIRouter(prefix="/api/dispatch", tags=["МитяGo"])
store = Store()


class Change(BaseModel):
    revision: int
    action: str
    key: str = ""
    worker: str = ""
    reason: str = Field(default="", max_length=500)
    data: dict | None = None


@router.get("")
def shift():
    return view(store.apply())


@router.get("/options/{key}")
def options(key: str):
    day = store.apply()
    if key not in day.jobs:
        raise HTTPException(404, "Заявка не найдена")
    job = day.jobs[key]
    planner = Planner(day)
    candidates, reason = planner.options(job)
    current = day.proposals.get(key) or job.owner
    candidates.sort(key=lambda c: c.worker != current)
    return dict(revision=day.revision, choices=[c.summary() for c in candidates], reason=reason)


@router.post("")
def change(body: Change):
    try:
        values = body.model_dump(exclude={"revision"})
        return view(store.apply(lambda day: command(day, **values), body.revision))
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValidationError as exc:
        problem = exc.errors()[0]
        field = ".".join(map(str, problem["loc"])) or "время"
        raise HTTPException(422, f"Проверьте поле «{field}» и формат данных") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/sample/{kind}.{ext}")
def sample(kind: Literal["masters", "orders"], ext: Literal["csv", "xlsx"]):
    mime = "text/csv" if ext == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(content=example(kind, ext), media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="{kind}.{ext}"'})


@router.post("/import")
def load(revision: Annotated[int, Form()], day: Annotated[date, Form()],
         orders: Annotated[UploadFile, File()], masters: Annotated[UploadFile | None, File()] = None,
         simulation: Annotated[bool, Form()] = True):
    def replace(previous: Day):
        people = parse(masters.filename or "", masters.file.read(LIMIT + 1), True) if masters else previous.workers
        jobs = parse(orders.filename or "", orders.file.read(LIMIT + 1), False)
        if any(job.actual and job.actual not in people for job in jobs.values()):
            raise ValueError("В столбце actual указан неизвестный мастер")
        result = Day(day=day, demo=simulation, workers=people, jobs=jobs, home_rule=previous.home_rule)
        result.record("import", f"Импортировано заявок — {len(jobs)}, мастеров — {len(people)}")
        return result

    try:
        return view(store.apply(replace, revision))
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
