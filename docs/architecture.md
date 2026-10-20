# Архитектура второго этапа

Назад в [README.md](../README.md). Правила расчёта: [algorithm.md](algorithm.md), HTTP-контракт: [api.md](api.md), ограничения: [assumptions.md](assumptions.md).

## Ядро и приложение

Второй этап добавляет ядро `backend/planner/kernel/` и предметные плагины `backend/planner/plugins/`. FastAPI подключает его через [api/kernel.py](../backend/planner/api/kernel.py): встроенные сценарии импортируются как дни с базовыми планами. [main.tsx](../frontend/src/main.tsx) запускает [App.tsx](../frontend/src/App.tsx), который читает дни и планы ядра и запускает `kernel.compute` через [useKernelPlanning.ts](../frontend/src/data/useKernelPlanning.ts). Прежние маршруты `/api/plans` сохранены для прежних планов; [api.ts](../frontend/src/api.ts) обслуживает этот путь и оставшиеся совместимые действия. Путь пользователя для каждого пункта задания указан в [stage2-implementation.md](stage2-implementation.md).

```mermaid
flowchart TD
    UI["React: карта, расписание, карточки"] --> HTTP["Команды, операции, запросы ядра"]
    UI --> LEGACY["Прежние планы: /api/plans"]
    LEGACY --> CORE["planner/core"]
    HTTP --> RUNTIME["kernel/runtime"]
    CONFIG["deployer.json и слои настроек"] --> RUNTIME
    PLUGINS["Предметные плагины"] --> RUNTIME
    RUNTIME --> INSTANCE["Instance: ограничения и цены"]
    INSTANCE --> ENGINE["Rust или OR-Tools"]
    ENGINE --> VALIDATOR["Валидатор ядра"]
    VALIDATOR --> STORE["Store: дни, планы, факты, журнал"]
    STORE --> READ["Модели чтения kernel.*"]
    READ --> HTTP
```

Прежний путь использует `core/validate.py`, новый - `kernel/runtime/validator.py`. Движок предлагает порядок заявок, валидатор вычисляет расписание, нарушения, стоимость и метрики. Проверки эквивалентности имеют ограниченную область, см. [assumptions.md](assumptions.md#валидаторы).

## Сборка и контракт плагина

[deployer.json](../backend/planner/kernel/runtime/deployer.json) задаёт состав и порядок плагинов, обязательные плагины и настройки развёртывания. Обязательны `engineer-link`, `field-http`, `reserve-pool`. [settings.py](../backend/planner/kernel/settings.py) объединяет слои `default`, `deployer`, `folder`, `plan`, `personal`; параметры с `x-layer: deployer` нельзя менять настройками варианта. Обязательные плагины сохраняются при выборе набора.

Плагин объявляет `MANIFEST` и функцию `register(api)`. Контракт описан в [manifest.py](../backend/planner/kernel/manifest.py) и [api.py](../backend/planner/kernel/api.py):

- `id`, `version`, `contract`, способности `provides`, зависимости `requires` и `optional`;
- необходимые пункты словаря `uses` и возможности движка `supports`;
- JSON Schema настроек и полей, схемы запросов, собственные типы записей;
- вклады через `api.add(...)` и хуки через `api.on(...)`;
- словари `i18n/ru.json` и `i18n/en.json`, сообщения с ключом и параметрами.

[loader.py](../backend/planner/kernel/runtime/loader.py) проверяет манифест, зависимости, схемы и права записи. Плагин получает ограниченный `View`, отдаёт изменения `Put`, `Delete`, `Reply` или отказ `Block`. Для поставщиков старта и длительности первый содержательный ответ определяет результат; ограничения, метрики и объяснения собираются из вкладов включённых плагинов.

| Предметная область | Плагины |
|---|---|
| Данные и норматив | `data-beeline`, `duration-normative` |
| Допустимость | `skills-equipment`, `time-windows`, `lunch-break` |
| Начало смены и поездки | `start-home`, `start-office`, `travel-roads`, `travel-transit`, `travel-basic`, `parking` |
| Качество, сложность и ресурсы | `rating`, `execution-facts`, `duration-variable`, `reserve-pool`, `fleet-size` |
| Действия диспетчера | `manual-edit`, `recommendations`, `emergency-dispatch` |
| Дополнительные критерии | `coverage-tiers`, `zones`, `stability`, `load-balance`, `short-day` |
| Факты с поля | `engineer-link`, `field-http`, `field-sim` |
| Проверка и выдача результата | `emergency-stress`, `reachability`, `export`, `kpi-industry` |

## Расчёт и строгие ярусы

[assembly.py](../backend/planner/kernel/runtime/assembly.py) переводит предметные вклады в общий `Instance` из [vocabulary.py](../backend/planner/kernel/vocabulary.py). В нём находятся заявки, маршруты, матрицы, ограничения и цены по ярусам. [day.py](../backend/planner/kernel/runtime/day.py) выполняет события, сборку, поиск, проверку и запись вариантов.

Порядок ярусов в деплойере: `emergency`, `pinned`, `coverage`, `rating`, `engineers`, `km`. Минимизируется вектор стоимости в этом порядке: при строгом сравнении улучшение младшего яруса не компенсирует ухудшение старшего. Наполнение ярусов, включая вес подключения и исключение аварий из рейтинговой цены, описано в [algorithm.md](algorithm.md#целевая-функция).

Если движок принимает одну сумму, `fold_tiers()` рассчитывает множители по верхним границам младших издержек и проверяет численные пределы. В деплойере разрешены слияния `rating: bounded` и `pinned: weighted` при нехватке разрядности. Применение записывается как `kernel.tier.bounded` или `kernel.tier.weighted`; такой запуск нельзя описывать как безусловно строгую реализацию всех ярусов. Готовые варианты сравниваются по вектору валидатора.

## Движки

По умолчанию выбран `engine-external`, в деплойере задан `threads: 1`. Плагин передаёт экземпляр Rust-решателю из [research/vrp-rs](../research/vrp-rs/) подпроцессом `vrp` либо по HTTP при заданном `url`. Переменная `PLANNER_VRP_BIN` задаёт путь к локальному бинарнику. Docker собирает его отдельной стадией и помещает в `/usr/local/bin/vrp`.

Следующий движок - `engine-ortools`. При недоступном выбранном движке план получает `kernel.engine.unavailable`, при неудачной попытке и переходе к следующему - `kernel.engine.fallback`. Идентификатор фактически использованного движка хранится в плане. Неподдержанное необязательное правило может дать `kernel.engine.dropped`; это само по себе не означает переключение движка. `engine-baseline` даёт базовый последовательный вариант. Замер движков приведён в [algorithm.md](algorithm.md#замер-rust-и-or-tools).

## Команды, операции и модели чтения

[commands.py](../backend/planner/kernel/runtime/commands.py) последовательно применяет команды: проверяет повтор запроса и версию плана, вызывает хуки, проверяет изменения, пишет журнал и сохраняет состояние. `kernel.select` выбирает вариант; `kernel.clock` двигает часы демонстрационного дня вперёд; `kernel.restart` создаёт новый запуск. Расчёт `kernel.compute` выполняется фоновой операцией с ходом, отменой и итогом. Отменённый до записи расчёт не записывает результат в день.

[read/](../backend/planner/kernel/runtime/read/) формирует модели чтения:

- `kernel.plan`: сохранённый план, расписание валидатора, метрики, неназначенные заявки и ручные изменения;
- `kernel.day`: исполнение на секунду дня, доступность инженеров и факты;
- `kernel.paths`: линии пути, включая объезды;
- `kernel.field`: отметки с поля;
- `kernel.tree`: папки, дни, планы и рекомендуемый вариант;
- `kernel.compare`: различия показателей, визитов и нарушений;
- `kernel.card` и `kernel.settings`: объяснения и действующие настройки.

План и фактическое состояние дня отвечают на разные вопросы. `Plan.basis` хранит ревизию входа расчёта, а `kernel.day` показывает текущую ревизию журнала. Расхождение признаков заморозки между моделями чтения отражено строкой G4 приёмки; равенство всех полей этих моделей не заявляется.

## Журнал, отмена и store

[changes.py](../backend/planner/kernel/changes.py) задаёт `CommandCall`, `Entry`, `Put`, `Delete`, `Committed`, `Conflict`. Журнал содержит автора, действие, прямые и обратные изменения, время, связь с причиной и отменённой записью. Повтор `request_id` того же автора возвращает прежний результат, а изменённый запрос с занятым идентификатором отклоняется.

`kernel.undo` с `plan_id` отменяет последнюю допустимую правку этой ветки и автора, включая характеристики дома и заметку о пересчёте. Событие, факт статуса или переход к другой ветке ограничивают стек; `kernel.redo` повторяет отменённое действие. Отмена не должна удалять отзывы и факты исполнения. Это журнал изменений, а не обратное перемещение часов.

[store.py](../backend/planner/kernel/runtime/store.py) хранит записи дня, общие записи, журнал, слои вариантов и оценки валидатора. Общими являются, в частности, отзывы и привязки устройств. Диск: `runtime/kernel/store/store.json` и `days/*.json`. Запись проходит через временные файлы и метку `commit.json`; при открытии незавершённая подтверждённая запись доводится до конца. Ошибка хранения возвращается клиенту, а не выдаётся за успех. Хранилище рассчитано на один процесс сервиса; состояния фоновых операций находятся в памяти процесса.

`kernel.save` и `kernel.load` реализованы в [saved.py](../backend/planner/kernel/runtime/saved.py): снимок включает планы, слои, расписания и журнал, загрузка создаёт отдельный день с новыми ID. Общие записи не перезаписываются. Их наличие в текущем коде нужно отличать от исторического XFAIL строки C2 приёмки.

Docker сохраняет `runtime` в томе `planner-state`; прежний каталог именованных планов дополнительно подключён как `saved-plans`. Он относится к прежнему API и не заменяет store ядра.
