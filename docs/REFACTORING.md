# Рефакторинг: ядро и предметные плагины

Техническое задание на переход от «планировщика для инженеров билайна» к
«вычислительному ядру планирования выездных работ + подключаемые предметные
области». Точка отсчёта — тег `hackathon-final` (коммит 39c34c3): это
последняя версия, специализированная под хакатон, к ней всегда можно
вернуться.

Документ — план, а не отчёт. Как и DESIGN.md §0–§20, он не правится задним
числом: отклонения по ходу работы записываются в §12 «Журнал отклонений».

---

## 0. Зачем и что должно получиться

Сейчас проект умеет одно: распределять заявки билайна между инженерами. Тот же
алгоритм годится для сантехников, бригад плиточников, курьеров с примеркой,
выездных ветеринаров — везде есть задания с адресом, окном и длительностью,
исполнители со стартовой точкой, сменой и способом передвижения, ограничения
совместимости и расходуемые ресурсы. Меняются только словарь, справочники,
формат входных файлов и правила, кто кому подходит.

Цель: **ядро не знает слов «инженер», «навык», «роутер» и «билайн»**. Всё,
что специфицирует предметную область, живёт в плагине. Билайн становится
одним из плагинов, и функционально после рефакторинга он делает ровно то же,
что сегодня: три участка, демо-набор, три события, ручное переназначение,
объяснения, сравнение с базовым вариантом и с фактом, загрузка CSV,
настраиваемое число бригад, перенос времени клиенту, геометрия по дорогам,
экспорт по ТЗ.

Критерий успеха один и проверяемый: **второй домен (например, сантехники)
подключается без единой правки в ядре и в интерфейсе** — только файлами
плагина, а в простом случае одним YAML.

### Что не делаем

* Не меняем алгоритмы: модель OR-Tools, лексикографику цели, штрафы, модель
  движения, схему перепланирования. Числа в планах после рефакторинга должны
  совпадать с числами до него (см. §9, регрессионный контур).
* Не добавляем возможностей: ни многодневного горизонта, ни авторизации,
  ни базы данных, ни второго языка интерфейса. Язык остаётся русским;
  плагин задаёт только словарь предметной области.
* Не переписываем DESIGN.md §0–§20. В §21 появится запись Д-7 со ссылкой
  на этот документ — и всё.

---

## 1. Инвентаризация: где ядро срослось с предметной областью

Ниже — каждое место, где сегодняшнее «ядро» знает про билайн или про
инженеров. Это одновременно и список работ, и чек-лист приёмки:
после рефакторинга ни одна строка из колонки «Что» не должна остаться
в `planner/core`.

| # | Файл | Что именно доменное | Куда уходит |
|---|---|---|---|
| 1 | `core/models.py` | Enum'ы `Skill`, `Transport`, `Priority`; поля `Order.skill`, `required_transport`, `work_type`, `description`, `priority_tier`, `district`; `Engineer.skills`, `transport`, `can_do()`, `skills_ru`; словари `SKILL_RU`, `TRANSPORT_RU`, `PRIORITY_RU`; `ReasonCode.NO_SKILL/NO_TRANSPORT/NO_EQUIPMENT`; `ScenarioMeta.source = "beeline"`; метрики `urgent_*`, `engineers_*` | Поля — в типизированные модели плагина (наследники `Job`/`Worker`); словари — в `Vocabulary`/`UiManifest` плагина; коды причин — обобщаются (§3.6) |
| 2 | `core/travel.py` | `PROFILES: dict[Transport, TransportProfile]` — скорости по типам транспорта; калибровка извилистости по Москве | Профили — в `TravelPolicy` плагина; калибровка — параметр политики со значением по умолчанию из ядра |
| 3 | `core/validate.py` | `check_static` проверяет навык и транспорт; `evaluate_route` считает оборудование; `Geo.__init__` импортирует `planner.ingest.equipment` — **ядро зависит от адаптера данных** | Проверки — через `Constraint`; оборудование — через `Consumable`; `Geo` получает плагин, а не импортирует справочник |
| 4 | `core/solver.py` | `_capable` через навык/транспорт; `DROP_PENALTY_BY_TIER` и `_drop_penalty` по ярусу и `Priority.URGENT`; `time_by_transport: dict[Transport, …]`; размерности оборудования по `geo.equipment`; обед 13:00–15:00/45 мин; `URGENT_LATENESS_WEIGHT` | Совместимость — из матрицы, посчитанной ядром по `Constraint`; штраф за пропуск и «как можно раньше» — из `PriorityPolicy`; матрицы времени — по идентификатору режима движения (строка), а не enum; вместимости — из `Consumable`; перерывы — из `BreakPolicy` |
| 5 | `core/reasons.py` | Иерархия причин по навыку → транспорту → оборудованию; тексты «ни у одного инженера нет навыка»; `extra_engineers_needed` создаёт виртуального `Engineer(skills=list(Skill), transport=CAR)` | Диагноз становится структурой (код + параметры), текст собирает рендерер по словарю; «универсальный исполнитель» — хук плагина |
| 6 | `core/explain.py` | Пять проверок карточки захардкожены (навык, транспорт, окно, смена, оборудование); `SKILL_RU`/`TRANSPORT_RU` в заголовках | Проверки собираются из `Constraint.explain()` и `Consumable.explain()` плюс две общие (окно, доступность) |
| 7 | `core/replan.py` | `EngineerUnavailableEvent`; `make_urgent_order` пишет «Глобальная проблема / Авария» и принудительно ставит `Priority.URGENT` | События обобщаются (§3.7); заготовка нового задания — из `UiManifest.event_forms` плагина |
| 8 | `core/metrics.py` | `urgent_total`/`urgent_assigned`; русские заголовки строк сравнения с «инженерами» | Счётчики по классам приоритета из `PriorityPolicy`; заголовки — через словарь |
| 9 | `core/control.py` | Целиком про контрольный файл билайна: фамилии бригад, `control_engineer`, профиль «все навыки, автомобиль» | В плагин билайна как реализация `ReferenceProvider` |
| 10 | `api/app.py` | `_config_region` с зашитыми `vostok/yugo-vostok/yugocentr`; `/api/reference` отдаёт навыки и транспорт; `/api/scenarios/upload` вызывает `beeline.load_region` + геокодер + `engineers.populate`; `resize` бригад; экспорт с ключами по ТЗ; `ScenarioBrief.engineers_min` | Доменные эндпоинты — в `APIRouter` плагина; вместо `/api/reference` — `/api/domains/{id}` с манифестом; экспорт — хук плагина с общим экспортом по умолчанию |
| 11 | `ingest/*` | `beeline.py`, `normatives.py`, `equipment.py`, `engineers.py`, `demo.py` — целиком домен. `geocode.py`, `address.py` — инфраструктура (провайдеры, кэш, русские адреса), домена не знают | Доменное — в плагин; геокодер и нормализация адресов — в `planner/infra/geocode` |
| 12 | `cli.py` | `build`, `geocode`, `engineers`, `demo`, `control`, `calibrate` — доменные команды | Плагин регистрирует свои подкоманды; в ядре остаются `plan`, `show`, `serve`, `domains` |
| 13 | `paths.py` | Один `data/` на всех: `config/`, `raw/`, `scenarios/`, `cache/` | `data/<domain>/…`; кэши инфраструктуры (геокодер, OSRM, геометрия) остаются общими |
| 14 | `frontend/src/types.ts` | Типы `Skill`, `Transport`; `SKILL_RU`, `TRANSPORT_RU`, `SKILL_COLOR` | Убираются. Интерфейс рисует по манифесту домена (§5) |
| 15 | `frontend/src/components/*` | `EventPanel` подставляет `skill: 'emergency'` и «норматив аварии — 80»; `Panels` — заголовки причин `NO_SKILL: 'нет навыка'`, «задействовано инженеров»; `Timeline`/`MapView` красят по навыку; `App` — легенда по навыкам, слайдер «бригад на смене» | Всё — из манифеста: словарь, поля карточек, чем красить, формы событий, заголовки причин и метрик, какие возможности (resize, reference) показывать |
| 16 | `backend/tests/conftest.py` | `make_order(skill=…)`, `make_engineer(skills=…, transport=…)` | Тесты ядра переезжают на доменно-нейтральный «игрушечный» домен из YAML (§6) |
| 17 | `tools/demo_flow.py` | Сценарий защиты билайна (тексты кнопок, названия) | Остаётся, переезжает в `plugins/beeline/tools/` |
| 18 | `data/config/*` | `normatives.csv`, `equipment.yaml`, `engineers.yaml`, `districts.csv` | `data/beeline/config/` |
| 19 | `README.md`, `docs/DATA.md`, `docs/ASSUMPTIONS.md` | Написаны про билайн | Остаются как документация плагина билайна; README ядра пишется заново (§10) |

Что в ядре **уже** нейтрально и переезжает без изменений по смыслу:
`baseline.py` (использует только `can_append`), `geometry.py`, `timeutil.py`,
`api/store.py`, `metrics.is_better`, схема перепланирования «заморозить
прошлое — пересчитать будущее», механика `best_insertion` и
`first_blocking_violation`, модель OR-Tools как таковая.

---

## 2. Целевая структура репозитория

```
backend/
  planner/                    ЯДРО. Правило: не импортирует ни один planner_* пакет.
    core/
      model.py                Job, Worker, Scenario, Plan, Route, Stop, Unassigned,
                              Metrics, Violation, Diff, события, PlanParams
      domain.py               Протоколы плагина: DomainPlugin, Constraint, Consumable,
                              TravelPolicy, PriorityPolicy, BreakPolicy, Vocabulary,
                              UiManifest, ScenarioSource, ReferenceProvider (§3)
      registry.py             Обнаружение плагинов (entry points) и доступ по id
      geo.py                  Geo: индексация точек, матрица совместимости, доступ к travel
      travel.py               TravelModel (прямая × извилистость), OsrmTravel; профили извне
      validate.py             evaluate_route / evaluate / can_append / best_insertion /
                              first_blocking_violation — через Constraint и Consumable
      solver.py               Модель OR-Tools, собранная из хуков плагина
      baseline.py             Без изменений по смыслу
      metrics.py              Общие метрики + счётчики по классам приоритета
      replan.py               Заморозка, события, Diff — без доменных текстов
      reasons.py              Структурный диагноз неназначенной; рендер по словарю
      explain.py              Карточки из Constraint.explain + общие проверки
      geometry.py             Без изменений
      timeutil.py             Без изменений
    infra/
      geocode/                providers.py, cache.py, address_ru.py, districts.py
      scenario_store.py       data/<domain>/scenarios/*.json
      plan_store.py           Бывший api/store.py
      paths.py                Пути с учётом домена
    api/
      app.py                  Общие эндпоинты; монтирует роутеры плагинов
      schemas.py              Wire-модели ответов
    cli.py                    plan, show, serve, domains + подкоманды плагинов

  planner_generic/            ПЛАГИН «ОБЩИЙ»: домен описывается одним YAML (§4).
    __init__.py               DOMAIN = load("domain.yaml")
    domain.py                 Реализация протоколов по данным YAML
    schema.py                 Схема domain.yaml (pydantic)

  planner_beeline/            ПЛАГИН БИЛАЙН: наследует generic, добавляет код.
    __init__.py               DOMAIN
    domain.yaml               навыки, транспорт, оборудование, ярусы, словарь, UI
    ingest.py                 бывший ingest/beeline.py (CSV → Scenario)
    normatives.py             бывший ingest/normatives.py
    workforce.py              бывший ingest/engineers.py (генератор, resize, min_count)
    demo.py                   бывший ingest/demo.py
    reference.py              бывший core/control.py
    export.py                 экспорт по ТЗ §2.4.2 (русские ключи)
    api.py                    APIRouter: upload, resize, reference
    cli.py                    build, geocode, engineers, demo, control, calibrate
    tools/demo_flow.py        сценарий защиты
    docs/                     README.md (бывший корневой), DATA.md, ASSUMPTIONS.md

  planner_plumbers/           ПЛАГИН-ПРИМЕР: только domain.yaml + генератор
    domain.yaml               случайного сценария. Существует ради приёмки (§8).
    sample.py

  tests/
    core/                     Тесты ядра на игрушечном YAML-домене; билайн не импортируют
    contract/                 Контракт плагина, параметризован по всем зарегистрированным
    beeline/                  Сегодняшние доменные тесты (specification, equipment,
                              engineers, ingest, control) — по смыслу без изменений
    golden/                   Эталоны, снятые на hackathon-final (§9)
    test_architecture.py      «ядро не импортирует плагины» — проверка по AST

data/
  beeline/  config/ raw/ scenarios/
  plumbers/ scenarios/
  cache/    geocode.json geometry/ osrm/        общие кэши инфраструктуры

frontend/                     Один интерфейс на все домены, рисует по манифесту (§5)
docs/
  REFACTORING.md              этот документ
  PLUGINS.md                  как написать домен (появится на этапе 6)
```

Плагины — обычные Python-пакеты рядом с ядром в том же репозитории. Ядро
находит их через entry points в `pyproject.toml`:

```toml
[project.entry-points."planner.domains"]
generic  = "planner_generic:DOMAIN"
beeline  = "planner_beeline:DOMAIN"
plumbers = "planner_plumbers:DOMAIN"
```

Выносить плагин в отдельный репозиторий не нужно, но станет возможно:
достаточно того же entry point в его собственном `pyproject.toml`.

---

## 3. Контракт плагина — `planner/core/domain.py`

Ниже — протоколы, которые реализует плагин. Сигнатуры даны как ТЗ: имена
и смысл обязательны, детали типов уточняются при реализации. Все методы,
вызываемые в горячих циклах (`Constraint.reject`, `Consumable.demand`),
ядро вызывает **один раз** на пару (исполнитель, задание) и кэширует
в `Geo` — плагину не нужно думать о производительности.

### 3.1 Модели ядра, которые плагин расширяет

```python
class Job(Base):                       # бывший Order
    id: str
    external_id: str = ""
    address: str
    lat: float | None; lon: float | None
    geocode_quality: GeocodeQuality = NONE
    service_min: int                   # бывший duration_min
    window_start: HHMM; window_end: HHMM
    attributes: dict[str, Any] = {}

class Worker(Base):                    # бывший Engineer
    id: str
    name: str
    start: Point
    available_from: HHMM; available_to: HHMM   # бывшие shift_start/shift_end
    mode: str                          # идентификатор режима движения (бывший transport)

class Scenario(Base):
    id: str; domain: str               # id плагина
    name: str; date: str
    base: Point                        # бывший office
    jobs: list[Job]; workers: list[Worker]
    events: list[Event]
    meta: ScenarioMeta
```

Плагин объявляет `job_model: type[Job]` и `worker_model: type[Worker]` —
pydantic-наследников с доменными полями (`skill`, `required_transport`,
`work_type`, `priority_tier`…). Ядро читает только поля базовых классов
и передаёт объекты в хуки плагина как есть, поэтому типизация внутри плагина
сохраняется полностью. При загрузке JSON-сценария ядро валидирует задания
и исполнителей моделями того плагина, чей `id` записан в `Scenario.domain`.

`mode` — строка, а не enum: ядру достаточно, чтобы у `TravelPolicy` был
профиль с таким именем.

### 3.2 Совместимость — `Constraint`

Статические ограничения «этот исполнитель в принципе не может выполнить это
задание» (сегодня — навык и требуемый транспорт).

```python
class Constraint(Protocol):
    code: str                                   # "skill", "transport"; идёт в Violation.code
    title: str                                  # «Навык», «Транспорт» — для карточки
    def reject(self, worker: Worker, job: Job) -> str | None:
        """Текст причины, если исполнитель не подходит; None — подходит."""
    def explain(self, worker: Worker, job: Job) -> str:
        """Строка «проверка пройдена» для карточки назначенной заявки."""
    def nobody(self, job: Job, workers: list[Worker]) -> str:
        """Текст диагноза, когда ВСЕ исполнители отвергнуты этим ограничением:
        «ни у одного инженера нет навыка „подключение“»."""
```

Ядро строит матрицу совместимости `compatible[worker][job]` один раз в
`Geo`; `check_static` в валидаторе, `_capable` в солвере, `VehicleVar`
в модели OR-Tools, фильтры в `reasons` и `explain` читают её.

### 3.3 Расходуемые ресурсы — `Consumable`

Обобщение оборудования: то, что исполнитель берёт на старте на весь день
и тратит по маршруту без пополнения. Для ядра — размерность вместимости.

```python
class Consumable(Protocol):
    kind: str                                   # "router"
    title: str                                  # «роутер»
    def demand(self, job: Job) -> int
    def capacity(self, worker: Worker) -> int
```

Ядро: по одной размерности OR-Tools на `kind` (как сегодня
`Equipment:{kind}`), нарастающий итог в `evaluate_route` с учётом
заблокированных визитов, код нарушения `NO_CAPACITY` с параметром `kind`,
строка «израсходовано X из Y» в карточке. Плагин без расходников
возвращает пустой список — модель не получает лишних размерностей.

### 3.4 Движение — `TravelPolicy`

```python
class TravelPolicy(Protocol):
    profiles: dict[str, TravelProfile]          # mode -> надбавка + кусочная скорость
    detour: tuple[tuple[float, float], ...]     # калибровка извилистости; есть значение по умолчанию
    osrm_profile: str = "driving"               # профиль дорожной сети для расстояний и геометрии
    def describe(self) -> str                   # текст для README и объяснений
```

`TravelModel` и `OsrmTravel` остаются в ядре, но получают профили снаружи
и индексируют матрицы времени по строке `mode`. Калибровочные значения
(1.74 … 1.19) становятся значением по умолчанию в ядре: они измерены по
Москве, но ничего доменного в них нет.

### 3.5 Приоритеты и перерывы — `PriorityPolicy`, `BreakPolicy`

```python
@dataclass(frozen=True)
class PriorityClass:
    code: str            # "emergency", "connection", "regular"
    title: str           # «авария»
    drop_penalty: int    # метры; сегодняшние 10M / 2M / 1M
    asap: bool           # «как можно раньше»: мягкая граница на начало

class PriorityPolicy(Protocol):
    classes: list[PriorityClass]                # порядок = порядок в метриках
    def of(self, job: Job) -> PriorityClass

@dataclass(frozen=True)
class Break:
    window_start_min: int; window_end_min: int; duration_min: int

class BreakPolicy(Protocol):
    def breaks(self, worker: Worker) -> list[Break]   # сегодняшний обед 13–15 / 45 мин
```

Метрики ядра считают `total`/`assigned` по каждому классу; сегодняшние
`urgent_total`/`urgent_assigned` — это класс `emergency`. Параметр
`PlanParams.lunch` переименовывается в `PlanParams.breaks`.

### 3.6 Причины неназначения и словарь

Диагноз в `reasons.py` становится структурой, а не строкой:

```python
class ReasonCode(StrEnum):
    INCOMPATIBLE = "INCOMPATIBLE"        # никто не подходит; параметр constraint=<code>
    NO_CAPACITY = "NO_CAPACITY"          # расходник; параметр kind
    AVAILABILITY = "AVAILABILITY"        # бывший SHIFT_MISMATCH
    UNREACHABLE = "UNREACHABLE"
    NO_SLOT = "NO_SLOT"                  # бывший CAPACITY («все заняты»)
    NO_COORDS = "NO_COORDS"
    CANCELLED = "CANCELLED"
    WORKER_UNAVAILABLE = "WORKER_UNAVAILABLE"
    MANUAL = "MANUAL"

class Diagnosis(Base):
    code: ReasonCode
    params: dict[str, Any]               # constraint, kind, nearest_worker, km, minutes …
    text: str                            # собран рендерером — то, что видит диспетчер
```

Иерархия «сначала самое общее» сохраняется, но обходит `Constraint`'ы
в порядке их объявления в плагине, а не «навык, потом транспорт». Тексты
собирает рендерер ядра из `Vocabulary`:

```python
@dataclass(frozen=True)
class Vocabulary:
    worker: tuple[str, str, str]         # («инженер», «инженера», «инженеров»)
    job: tuple[str, str, str]            # («заявка», «заявки», «заявок»)
    base: str                            # «офис участка»
    extra_worker: str                    # «дополнительный инженер»
```

Плагин может подменить любой рендерер целиком (`DomainPlugin.render`),
но для билайна этого не потребуется: сегодняшние тексты воспроизводятся
словарём и `Constraint.nobody()`.

### 3.7 События

```python
class JobAddedEvent:         type = "job_added";         time; job: Job
class JobCancelledEvent:     type = "job_cancelled";     time; job_id
class WorkerUnavailableEvent: type = "worker_unavailable"; time; worker_id
```

Ядро больше не назначает добавленному заданию приоритет само: класс
приоритета определяет `PriorityPolicy.of(job)` по полям задания, которые
заполнила форма интерфейса по `UiManifest.event_forms`. Для билайна форма
«срочная заявка» по умолчанию ставит `work_type="Глобальная проблема"`,
`skill="emergency"`, длительность 80 — ровно как сегодня.

### 3.8 Плагин целиком

```python
class DomainPlugin(Protocol):
    id: str; title: str
    job_model: type[Job]; worker_model: type[Worker]
    constraints: list[Constraint]
    consumables: list[Consumable]
    travel: TravelPolicy
    priority: PriorityPolicy
    breaks: BreakPolicy | None
    vocabulary: Vocabulary
    ui: UiManifest                                            # §5

    def universal_worker(self, scenario: Scenario) -> Worker:
        """Исполнитель, подходящий всему: для оценки «нужно ещё +N» (reasons.extra_workers_needed)."""

    # --- необязательные расширения; у ядра есть поведение по умолчанию ---
    def scenario_sources(self) -> list[ScenarioSource]:      # адаптеры входных файлов (upload)
    def reference(self, scenario) -> ReferenceProvider | None: # сопоставление с фактом
    def resize_workers(self, scenario, count: int) -> Scenario:  # число бригад
    def min_workers(self, scenario) -> int:
    def export(self, plan, geo) -> dict:                     # доменный экспорт; по умолчанию — общий
    def register_cli(self, subparsers) -> None:
    def api_router(self) -> APIRouter | None:
```

Ядро вызывает необязательные методы через `getattr(..., None)`; их
отсутствие — штатный случай, и интерфейс по манифесту знает, какие
возможности показывать (`ui.features`).

---

## 4. Плагин `generic`: домен из YAML

Большинству предметных областей код не нужен. `planner_generic` реализует
все протоколы §3 по описанию:

```yaml
id: plumbers
title: Сантехники
vocabulary: { worker: [сантехник, сантехника, сантехников], job: [вызов, вызова, вызовов], base: диспетчерская, extra_worker: дополнительный сантехник }

capabilities:                 # Constraint "capability": job.capability ∈ worker.capabilities
  water:  Водопровод
  heating: Отопление
  gas:    Газ (допуск)

modes:                        # TravelPolicy; required_mode — Constraint "mode"
  van:  { overhead_min: 5, segments: [[3, 18], [10, 28], [30, 45], [null, 65]] }
  foot: { overhead_min: 0, segments: [[null, 4.5]] }

consumables:                  # Consumable по атрибуту задания и запасу исполнителя
  mixer: { title: смеситель, demand_attr: needs.mixer, capacity_attr: stock.mixer, default_capacity: 3 }

priority:                     # PriorityPolicy по атрибуту задания
  attr: priority_class
  classes:
    - { code: emergency, title: авария,  drop_penalty: 10000000, asap: true }
    - { code: regular,   title: плановый, drop_penalty: 1000000 }

breaks: { window: ["13:00", "15:00"], duration_min: 45 }

ui:                           # §5
  color_by: capability
  job_fields: [capability, priority_class]
  worker_fields: [capabilities, mode]
  event_forms:
    job_added: { defaults: { priority_class: emergency, service_min: 60 }, fields: [capability, service_min] }
```

`planner_beeline` наследует `generic`: его `domain.yaml` описывает навыки,
транспорт, оборудование и ярусы, а код добавляет только то, что YAML
не выразит — адаптер CSV с нормативами, генератор инженеров с инвариантами
и выездными базами, сборку демо-набора, сопоставление с контролем, экспорт
по ТЗ и команды CLI.

---

## 5. Интерфейс по манифесту

Фронтенд перестаёт знать про навыки и транспорт. При выборе сценария он
запрашивает `GET /api/domains/{id}` и получает `UiManifest`:

```ts
interface UiManifest {
  id: string; title: string
  vocabulary: { worker: [string, string, string]; job: [...]; base: string }
  color_by: string                                  // ключ атрибута задания
  palette: Record<string, string>                   // значение атрибута -> цвет
  legend: { key: string; title: string }[]
  job_fields: { key: string; title: string; kind: 'text'|'enum'|'minutes'|'list' }[]
  worker_fields: { key: string; title: string; kind: ... }[]
  enums: Record<string, Record<string, string>>     // capability -> {local: 'Локальные работы', …}
  reason_titles: Record<string, string>
  event_forms: { job_added: { fields: [...]; defaults: Record<string, unknown> } }
  features: { resize: boolean; reference: boolean; upload: boolean; breaks: boolean; reschedule: boolean }
  metric_titles: Record<string, string>
}
```

Что меняется в компонентах:

* `types.ts`: `Job`/`Worker` с базовыми полями и `[key: string]: unknown`;
  `SKILL_RU`, `TRANSPORT_RU`, `SKILL_COLOR` удаляются.
* Карточка задания и строка исполнителя рисуют `job_fields`/`worker_fields`
  по манифесту; значения enum'ов подписываются через `enums`.
* `MapView`, `Timeline`: цвет = `palette[job[color_by]]`.
* `EventPanel`: форма нового задания строится по `event_forms.job_added`;
  «Исполнитель недоступен» подписывается словарём.
* `Panels`: заголовки причин и метрик — из манифеста; блок «как распределили
  вручную» и слайдер числа исполнителей показываются по `features`.
* `App`: легенда — из `legend`; сценарии сгруппированы по домену, если
  доменов больше одного.

Русские тексты интерфейса, не зависящие от домена («Построить план»,
«Метрики», «Не назначено»), остаются в коде.

---

## 6. Тесты

Четыре слоя, каждый со своей ответственностью.

**`tests/core/`** — ядро на игрушечном домене. `conftest.py` собирает
`planner_generic` из встроенного YAML (три возможности a/b/c, режимы `car`
и `foot`, один расходник) и строит те же «шесть заданий, три исполнителя»,
что сегодня. Сюда переезжают `test_validate`, `test_solver`, `test_replan`,
`test_reschedule`, `test_baseline`, `test_explain`, `test_travel`,
`test_geometry`, `test_timeutil`, `test_api` (общая часть). Ни один из них
не импортирует `planner_beeline`.

**`tests/contract/`** — контракт плагина, параметризован по
`registry.all()`. Для каждого домена: манифест валиден; у каждого
исполнителя из каждого сценария есть профиль движения; `universal_worker`
проходит все `Constraint` для всех заданий; `reject` и `explain` согласованы
(если `reject` вернул None, `explain` не падает); каждый сохранённый сценарий
загружается, план строится и валидатор не находит нарушений.

**`tests/beeline/`** — сегодняшние `test_specification`, `test_equipment`,
`test_engineers`, `test_ingest`, `test_control`, `test_address`,
`test_geocode`, доменная часть `test_api`. По смыслу не меняются; правятся
только импорты и имена.

**`tests/golden/` + `test_architecture.py`** — регрессионный контур (§9)
и правило зависимостей: обход AST всех модулей `planner/` — ни одного
`import planner_*`.

Полный прогон должен укладываться в сегодняшние ~3 минуты; тесты с
солвером используют `time_limit_s ≤ 6`, как и сейчас.

---

## 7. Этапы

Каждый этап заканчивается зелёным полным прогоном тестов и отдельным
коммитом (или серией). Порядок обязателен для этапов 0–2; этапы 3, 4, 5
после этапа 2 независимы и делаются параллельно разными людьми.

### Этап 0. Страховка *(S)*

* Снять эталоны на `hackathon-final` (§9) и положить в `tests/golden/`.
* Добавить `test_architecture.py` — пока с `xfail`, чтобы видеть момент,
  когда правило начнёт выполняться.
* Завести `docs/REFACTORING.md` (этот файл) и ветку `refactor/core`.

### Этап 1. Механическое переименование *(M)*

Только имена, никаких структурных изменений. Одним проходом по бэкенду,
фронтенду, тестам, `tools/` и данным:

| Было | Стало |
|---|---|
| `Order`, `orders`, `order_id` | `Job`, `jobs`, `job_id` |
| `Engineer`, `engineers`, `engineer_id` | `Worker`, `workers`, `worker_id` |
| `Order.duration_min` | `Job.service_min` |
| `Engineer.shift_start/shift_end` | `Worker.available_from/available_to` |
| `Engineer.transport` | `Worker.mode` (значения пока те же строки) |
| `Scenario.office` | `Scenario.base` |
| `Metrics.engineers_total/used`, `extra_engineers_needed` | `workers_total/used`, `extra_workers_needed` |
| `ReasonCode.CAPACITY` / `SHIFT_MISMATCH` / `ENGINEER_UNAVAILABLE` | `NO_SLOT` / `AVAILABILITY` / `WORKER_UNAVAILABLE` |
| `UrgentOrderEvent` / `CancelOrderEvent` / `EngineerUnavailableEvent` | `JobAddedEvent` / `JobCancelledEvent` / `WorkerUnavailableEvent` |
| `PlanParams.lunch` | `PlanParams.breaks` |

Доменные поля (`skill`, `required_transport`, `work_type`, `priority_tier`,
`skills`) на этом этапе **не трогаются** — они уедут в плагин на этапе 2.
Сохранённые сценарии `data/scenarios/*.json` пересобираются скриптом
миграции, эталоны §9 перекладываются тем же скриптом. Это единственный
этап, где меняется формат API; фронтенд и `tools/demo_flow.py` правятся
в нём же.

Почему отдельным этапом: переименование — самый массовый и самый
механический источник ошибок; его надо проверить голденами в чистом виде,
до того как поменяется хоть одна строка логики.

### Этап 2. Протоколы и плагин билайна *(L — ядро работы)*

Ввести `core/domain.py`, `core/registry.py`, пакет `planner_beeline` и
перевести ядро на хуки. Внутри этапа — подэтапы, каждый со своим зелёным
прогоном:

* **2a.** `Constraint` + матрица совместимости в `Geo`; `validate.check_static`,
  `solver._capable`/`VehicleVar`, `reasons`, `explain` читают матрицу.
  Навык и транспорт становятся двумя `Constraint` в `planner_beeline`.
* **2b.** `Consumable`; оборудование уезжает из `Geo`/`validate`/`solver`
  в плагин. Исчезает импорт `planner.ingest.equipment` из ядра.
* **2c.** `TravelPolicy`: профили из плагина, `mode` — строка, матрицы
  по строке.
* **2d.** `PriorityPolicy` и `BreakPolicy`; `DROP_PENALTY_BY_TIER`, обед
  и `Priority.URGENT` уходят из солвера; метрики по классам.
* **2e.** Структурный `Diagnosis`, `Vocabulary`, рендерер; из `reasons`
  и `explain` исчезают `SKILL_RU`/`TRANSPORT_RU`; `universal_worker`.
* **2f.** События §3.7; `make_urgent_order` → заготовка из манифеста.
* **2g.** Перенос `ingest/*`, `control.py`, `cli`-команд, доменных
  эндпоинтов и `data/` в плагин; `paths` по домену; `Scenario.domain`;
  типизированные `job_model`/`worker_model`; `/api/domains/{id}`.
  `test_architecture.py` снимает `xfail`.

По окончании этапа домен один — билайн, но ядро о нём не знает.

### Этап 3. `planner_generic` и тесты ядра *(M)*

YAML-схема §4, реализация протоколов по ней, `planner_beeline` переводится
на наследование от generic (его `domain.yaml` заменяет часть кода).
`tests/core/` переезжают на игрушечный YAML-домен; появляются
`tests/contract/`.

### Этап 4. Интерфейс по манифесту *(M)*

§5 целиком. Проверка — `tools/demo_flow.py` со снимками: сценарий защиты
билайна выглядит так же, как до рефакторинга.

### Этап 5. Второй домен *(S)*

`planner_plumbers`: `domain.yaml` и генератор случайного сценария на 40
вызовов и 6 сантехников. Приёмка §8.

### Этап 6. Документация и упаковка *(S)*

`docs/PLUGINS.md` — как написать домен (по шагам, на примере plumbers);
новый корневой README про ядро; README билайна переезжает в
`planner_beeline/docs/`; DESIGN.md §21 получает Д-7; `Dockerfile`,
`docker-compose.yml`, `pyproject.toml` (entry points, `pip install -e .`
должен наконец работать — сейчас запуск требует `PYTHONPATH=backend`).

Оценка трудоёмкости грубая, в человеко-днях одного разработчика, знакомого
с кодом: S — 1–2, M — 3–5, L — 8–12. Этап 2 — единственный, где стоит
ожидать сюрпризов; он же не распараллеливается.

---

## 8. Приёмка

Рефакторинг закончен, когда выполняется всё перечисленное:

1. `tests/test_architecture.py` зелёный: `planner/` не импортирует
   `planner_*`.
2. Полный прогон тестов зелёный; голдены §9 совпадают.
3. Для каждого из четырёх сценариев билайна `python -m planner.cli plan`
   с параметрами `objective=min_distance, time_limit_s=20, seed=42` даёт
   метрики в коридоре §9.
4. `tools/demo_flow.py screenshots` проходит; снимки визуально совпадают
   с сегодняшними (тот же набор элементов, те же тексты).
5. Плагин `plumbers` подключается **без правок вне своего пакета**:
   сценарий строится, интерфейс показывает вызовы, сантехников, легенду
   по возможностям, форму «новый вызов», причины неназначения — все тексты
   в словаре домена, ни одного слова «инженер» или «заявка» на экране.
6. `pip install -e .` и `python -m planner.cli serve` работают без
   `PYTHONPATH`.
7. `docs/PLUGINS.md` позволяет человеку, не читавшему ядро, написать
   третий домен по образцу plumbers.

---

## 9. Регрессионный контур

OR-Tools с лимитом времени недетерминирован, поэтому эталоны двух видов.

**Точные** (детерминированные вычисления, сравниваются побайтно после
нормализации имён):

* базовый вариант (`baseline.plan`) для каждого сценария — маршруты,
  времена, метрики;
* `validate.evaluate` на фиксированном назначении (взять план билайна из
  `hackathon-final` и сохранить его `assignment`) — все `Stop`'ы и метрики;
* `reasons.diagnose` на тех же неназначенных — коды и тексты;
* матрицы `TravelModel` (haversine) для каждого сценария — контрольная
  сумма.

**Коридоры** (оптимизатор с `time_limit_s=20`, `seed=42`, каждый из
`min_engineers` и `min_distance`, три прогона): `assigned` не ниже
минимума из прогонов на `hackathon-final`; `workers_used` не выше максимума;
`distance_total_km` не выше максимума × 1,03; нарушений 0.

Эталоны снимаются **до** этапа 1 на `hackathon-final` и лежат в
`tests/golden/` вместе со скриптом снятия, чтобы их можно было пересоздать
и сравнить.

---

## 10. Решения, принятые по умолчанию

Каждое можно оспорить до начала этапа, к которому оно относится.

1. **Имена в ядре нейтральные (`Job`, `Worker`, `base`), формат API
   меняется один раз, на этапе 1.** Альтернатива — оставить `order`/`engineer`
   на проводе и переводить в плагине — удваивает модели и оставляет
   «инженера» в ядре, то есть не решает задачу.
2. **Плагины — пакеты в этом же репозитории**, обнаружение через entry
   points. Отдельные репозитории — возможны потом, механизм тот же.
3. **Язык один — русский.** Плагин задаёт словарь и подписи, не локаль.
4. **Домен из YAML — основной путь**, код — для того, что YAML не выразит.
   Билайн реализуется как «YAML + код», чтобы generic был проверен на
   реальном домене, а не только на игрушечном.
5. **Данные по доменам: `data/<domain>/`**, общие кэши инфраструктуры —
   в `data/cache/`.
6. **Геокодер и нормализация русских адресов — инфраструктура ядра**, не
   плагин: они нужны любому домену с адресами в России.
7. **Второй домен — сантехники**, потому что у них естественно есть всё:
   допуски (газ), фургон или пешком, расходники, аварии.

---

## 11. Риски

| Риск | Мера |
|---|---|
| Ошибки при массовом переименовании | Этап 1 отдельно, только имена, голдены §9 |
| Хуки плагина в горячих циклах замедлят объяснения (`best_insertion` вызывает `evaluate_route` O(n²) раз) | Матрица совместимости и потребности расходников считаются один раз в `Geo`; замер времени `explain.attach` до/после |
| Generic-YAML разрастётся в «язык программирования» | Схема §4 фиксируется на этапе 3; всё, что не влезло, — код в плагине, а не новые ключи YAML |
| Интерфейс по манифесту потеряет удобство сегодняшнего (специфические подписи, «норматив аварии — 80») | `event_forms.defaults` и `job_fields` покрывают сегодняшние случаи; снимки `demo_flow` как приёмка |
| Этап 2 растянется, ветка разойдётся с `master` | В `master` в это время ничего не делается; подэтапы 2a–2g коммитятся по одному |
| Голдены на недетерминированном солвере ложно краснеют | Коридоры, а не точные числа; три прогона на снятии |

---

## 12. Журнал отклонений

Пусто. Заполняется по ходу работы в формате DESIGN.md §21: что планировали,
что сделали, почему.
