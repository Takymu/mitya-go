"""Тексты для диспетчера: ключ сообщения и параметры, перевод выводит интерфейс."""

from __future__ import annotations

from pydantic import BaseModel, Field

from planner.kernel import FROZEN

Param = str | int | float | bool | tuple[str, ...]


class Message(BaseModel):
    """Ключ `<пространство>.<путь>` и параметры шаблона ICU MessageFormat."""

    model_config = FROZEN

    key: str = Field(pattern=r"^[a-z][a-z0-9-]*(\.[a-z0-9][a-z0-9-]*)+$")
    params: dict[str, Param] = {}


def message(namespace: str, path: str, /, **params: Param) -> Message:
    """Сообщение из пространства namespace: плагин передаёт свой id, база передаёт KERNEL."""
    return Message(key=f"{namespace}.{path}", params=params)
