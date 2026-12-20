"""Отчёт стресс-проверки: ячейки момент-адрес, худшие вперёд, и запрос отчёта плана."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from planner.kernel import FROZEN
from planner.kernel.api import View
from planner.kernel.records import Plan


@dataclass(frozen=True)
class Cell:
    """Пара момент и адрес: реакция в минутах или None, если аварию не поставили, потери и причина сбоя пересчёта."""

    moment: int
    order_id: str
    reaction: int | None = None
    lost: int = 0
    failure: str | None = None


@dataclass(frozen=True)
class Report:
    """Отчёт по версии плана: id это id плана, ячейки худшими вперёд, худшие момент и адрес, число сбоев."""

    id: str
    version: int = 0
    made: str = ""
    cells: tuple[Cell, ...] = ()
    worst_at: int | None = None
    worst_address: str | None = None
    failed: int = 0


class CellView(BaseModel):
    """Строка таблицы отчёта."""

    model_config = FROZEN

    moment: int
    order_id: str
    reaction: int | None = None
    lost: int = 0
    failure: str | None = None


class ReportView(BaseModel):
    """Ответ запроса: отчёт плана, признак устаревания, таблица худшими вперёд и число сбоев пересчёта."""

    model_config = FROZEN

    plan_id: str | None = None
    version: int | None = None
    stale: bool = False
    cells: tuple[CellView, ...] = ()
    worst_at: int | None = None
    worst_address: str | None = None
    failed: int = 0


def sorted_cells(cells: Sequence[Cell]) -> tuple[Cell, ...]:
    """Ячейки худшими вперёд: непоставленная авария, больше потерь, дольше реакция; сбои пересчёта в конце."""
    return tuple(sorted(cells, key=severity))


def severity(cell: Cell) -> tuple[int, int, int, int, int, str]:
    """Ключ худшести ячейки."""
    served = 0 if cell.reaction is None else 1
    return (cell.failure is not None, served, -cell.lost, -(cell.reaction or 0), cell.moment, cell.order_id)


def read_report(args: Mapping[str, Any], view: View) -> ReportView:
    """Отчёт плана запроса; отчёт другой версии, предка или, если их нет, самый новый отчёт дня с признаком stale."""
    current = view.plan
    reports = {item.id: item for item in view.all(Report)}
    if current is None:
        return ReportView()
    found = reports.get(current.id) or ancestor(view, current, reports)
    if found is None and reports:
        found = max(reports.values(), key=lambda item: item.made)
    if found is None:
        return ReportView(plan_id=current.id, version=current.version)
    return answer(found, stale=(found.id, found.version) != (current.id, current.version))


def ancestor(view: View, plan: Plan, reports: Mapping[str, Report]) -> Report | None:
    """Отчёт ближайшего предка плана по цепочке parent_id."""
    seen = {plan.id}
    parent_id = plan.parent_id
    while parent_id is not None and parent_id not in seen:
        if parent_id in reports:
            return reports[parent_id]
        seen.add(parent_id)
        parent = view.get(Plan, parent_id)
        parent_id = parent.parent_id if parent else None
    return None


def answer(report: Report, stale: bool) -> ReportView:
    """Ответ по отчёту с таблицей худшими вперёд."""
    return ReportView(
        plan_id=report.id,
        version=report.version,
        stale=stale,
        cells=tuple(
            CellView(
                moment=item.moment,
                order_id=item.order_id,
                reaction=item.reaction,
                lost=item.lost,
                failure=item.failure,
            )
            for item in sorted_cells(report.cells)
        ),
        worst_at=report.worst_at,
        worst_address=report.worst_address,
        failed=report.failed,
    )
