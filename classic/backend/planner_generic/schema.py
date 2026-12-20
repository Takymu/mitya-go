"""Схема `domain.yaml` — описание предметной области без кода.

Большинству областей выездных работ код не нужен: достаточно сказать, как
называются задание и исполнитель, какие бывают допуски и способы
передвижения, что берут с собой и что делать первым. Всё, что сюда не
укладывается, пишется кодом в плагине (docs/REFACTORING.md §4).

Схема намеренно маленькая. Новый ключ появляется, только когда без него
не обойтись ни одной реальной области; иначе YAML превращается в язык
программирования, а это хуже кода.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NounSpec(Strict):
    """Слово во всех падежах, что встречаются в шаблонах ядра, и его род."""

    nom: str
    gen: str
    dat: str
    acc: str
    nom_pl: str
    gen_pl: str
    dat_pl: str
    gender: Literal["m", "f", "n"]


class VocabularySpec(Strict):
    job: NounSpec
    worker: NounSpec
    shift: NounSpec
    resources: NounSpec
    base: str = "база"
    compatibility: str = "по требованиям"
    capable: str = "с подходящими допусками"


class ModeSpec(Strict):
    """Способ передвижения: надбавка на подход и кусочно-постоянная скорость.

    `segments` — пары [до какого км, скорость км/ч]; у последнего участка
    граница — null, то есть «и дальше».
    """

    title: str
    overhead_min: float = 0.0
    segments: list[tuple[float | None, float]] = Field(min_length=1)


class CapabilitiesSpec(Strict):
    """Допуски: у задания — один требуемый, у исполнителя — список имеющихся."""

    #: Заголовок проверки в карточке: «Допуск».
    title: str = "Допуск"
    #: Коротко об отказе: «нет допуска».
    missing: str = "нет допуска"
    #: Код допуска → название для пользователя.
    items: dict[str, str]


class ConsumableSpec(Strict):
    title: str
    #: Сколько исполнитель берёт с собой, если у него не указано своё.
    capacity: int


class PriorityClassSpec(Strict):
    code: str
    title: str
    drop_penalty: int
    asap: bool = False


class PrioritySpec(Strict):
    classes: list[PriorityClassSpec] = Field(min_length=1)
    #: Класс задания, у которого он не указан.
    default: str


class BreakSpec(Strict):
    """Перерыв: `duration_min` минут где-то внутри окна `window`."""

    window: tuple[str, str]
    duration_min: int


class FieldSpec(Strict):
    """Поле задания или исполнителя, которое показывает интерфейс."""

    key: str
    title: str
    #: Как рисовать: обычный текст, значение перечисления, список значений,
    #: минуты или время «ЧЧ:ММ».
    kind: Literal["text", "enum", "enum_list", "mode", "minutes", "time"] = "text"
    #: Для kind=enum и enum_list — какое перечисление подписывает значения.
    enum: str | None = None


class EventFormSpec(Strict):
    """Форма события в интерфейсе: что диспетчер заполняет и что подставляется."""

    title: str
    fields: list[FieldSpec] = Field(default_factory=list)
    defaults: dict[str, object] = Field(default_factory=dict)


class MetricBadgeSpec(Strict):
    text: str
    hint: str = ""


class UiSpec(Strict):
    """Что интерфейсу нужно знать, чтобы нарисовать эту область."""

    #: По какому полю задания раскрашивать карту и диаграмму.
    color_by: str | None = None
    #: Значение поля → цвет.
    palette: dict[str, str] = Field(default_factory=dict)
    #: Перечисления: имя → {значение: название для пользователя}.
    enums: dict[str, dict[str, str]] = Field(default_factory=dict)
    job_fields: list[FieldSpec] = Field(default_factory=list)
    worker_fields: list[FieldSpec] = Field(default_factory=list)
    #: Формы событий по типу: job_added, job_cancelled, worker_unavailable.
    event_forms: dict[str, EventFormSpec] = Field(default_factory=dict)
    #: Подпись ссылки на выгрузку результата; None — «План в JSON».
    export_title: str | None = None
    #: Значок у двух главных метрик сравнения (например, «обязательна по ТЗ»);
    #: None — без значка.
    metric_badge: MetricBadgeSpec | None = None


class DomainSpec(Strict):
    id: str
    title: str
    vocabulary: VocabularySpec
    modes: dict[str, ModeSpec] = Field(min_length=1)
    osrm_profile: str = "driving"
    capabilities: CapabilitiesSpec | None = None
    consumables: dict[str, ConsumableSpec] = Field(default_factory=dict)
    priority: PrioritySpec
    breaks: BreakSpec | None = None
    ui: UiSpec = Field(default_factory=UiSpec)
