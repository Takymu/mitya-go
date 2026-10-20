# HTTP API второго этапа

Назад в [README.md](../README.md). Устройство сервиса: [architecture.md](architecture.md).

Адрес локального сервиса: `http://127.0.0.1:8000`, схема FastAPI: `/docs`. Источник маршрутов ядра: [runtime/http.py](../backend/planner/kernel/runtime/http.py), команд: [runtime/commands.py](../backend/planner/kernel/runtime/commands.py), моделей: [changes.py](../backend/planner/kernel/changes.py) и [views.py](../backend/planner/kernel/views.py). Имена плагинных обработчиков образуются из `id` плагина и ключа регистрации `api.add(...)`.

Дев-сервер интерфейса (`npm run dev`, порт 5173) направляет запросы `/api` на `http://127.0.0.1:8000`. Если сервис запущен на другом порту (`serve --port N`), адрес передают переменной `VITE_API_TARGET`, иначе интерфейс молча работает с тем сервисом, который занимает порт 8000:

```bash
VITE_API_TARGET=http://127.0.0.1:8001 npm --prefix frontend run dev -- --port 5174
```

## Общие правила

Для диспетчера `X-Session` задаёт автора команд и область повторов и отмены. Без Bearer-токена сервер создаёт лицо `session`; это демонстрационная сессия, а не вход с проверкой пароля. `Authorization: Bearer <token>` разрешается через поставщика `actor`, в штатном составе через `engineer-link`.

Команда имеет поля `name`, `args`, `request_id`, необязательные `day_id`, `plan_id`, `expected_version`, `at`. Если указан `plan_id`, обязателен `expected_version`. `at` - минута от полуночи; `at_s` в фактах и запросах дня - секунда дня. Нельзя смешивать эти единицы. `request_id` обязателен: точный повтор от того же автора не применяет действие заново; изменённый запрос с тем же идентификатором отклоняется.

Успешная команда возвращает `Committed`: `seq`, `day_id`, `plan_id`, `version`, `result`. Конфликт версии даёт HTTP 409, отказ проверки или неверная схема - 422, неизвестное лицо - 401. Для отдельных запросов отсутствующий день или план даёт 404. Ошибка диска даёт 503. Сообщения ядра содержат ключ и параметры для локализации. Превышение лимита тела возвращает 413.

## Команды

`POST /api/commands` принимает `CommandCall` целиком. Имена ниже подтверждены обработчиками ядра и регистрациями плагинов.

| Имя | Контекст и `args` | Действие |
|---|---|---|
| `kernel.select` | `plan_id`, `expected_version` | Сделать рассчитанный вариант выбранным планом дня |
| `kernel.undo` | День, при отмене правки плана также план и версия | Отменить последнее допустимое действие автора в выбранной области |
| `kernel.redo` | День и при необходимости план с версией | Повторить отменённое действие |
| `kernel.restart` | День | Создать новый запуск дня с сохранением прежней истории |
| `kernel.save` | План; `{name}` | Сохранить именованный снимок дня с планами и историей, вернуть `saved_id` |
| `kernel.load` | Исходный день; `{saved_id}` | Восстановить снимок отдельным днём с новыми ID планов |
| `kernel.clock` | День; `args: {at_s}` | Перевести часы симуляции вперёд |
| `manual-edit.move` | План; `{order_id, engineer_id, position}` | Назначить или переставить заявку с проверкой допустимости |
| `manual-edit.unassign` | План; `{order_id}` | Снять будущую заявку с маршрута |
| `manual-edit.pin`, `manual-edit.unpin` | План; `{order_id}` | Закрепить или снять закрепление |
| `execution-facts.complete` | День; `{order_id}` | Подтвердить завершённый визит фактического исполнителя |
| `execution-facts.feedback` | День; `{order_id, stars, comment}` | Создать или заменить отзыв о подтверждённой работе |
| `execution-facts.withdraw` | День; `{order_id}` | Удалить отзыв, сохранив факт выполнения |
| `duration-variable.set-factors` | День или план; `{order_id, factors}` | Изменить характеристики будущей работы; с контекстом плана правка и заметка о пересчёте участвуют в его отмене |
| `recommendations.today` | План; `{order_id, window, agreed:true}` | Повторно проверить и применить согласованное окно |
| `recommendations.tomorrow` | План; `{order_id, agreed:true}` | Отложить заявку в очередь следующего дня |
| `engineer-link.issue`, `engineer-link.revoke` | День; `{engineer_id}` | Выдать новую привязку устройства или отозвать её |
| `field-http.push` | День, без `plan_id`; `{events:[...]}` | Принять пакет фактов с поля |
| `field-sim.connect`, `field-sim.disconnect` | День; `{}` | Включить или выключить имитацию GPS для инженеров без ссылки устройства |

Например, часы дня, полученного после импорта:

```json
{
  "name": "kernel.clock",
  "day_id": "<day_id>",
  "request_id": "clock-start",
  "args": {"at_s": 0}
}
```

Идентификаторы в угловых скобках заменяются значениями из ответа сервера. Для следующего отдельного действия используется новый `request_id`; сброс времени назад не заменяет `kernel.restart`.

## Фоновые операции

`POST /api/operations/<name>` принимает тот же конверт команды; имя в пути определяет операцию. `kernel.compute` запускается здесь, а не как синхронная команда `/api/commands`.

```json
{
  "name": "kernel.compute",
  "day_id": "<day_id>",
  "request_id": "compute-first",
  "args": {
    "settings": {
      "kernel": {"from_scratch": true, "engine": "engine-external"},
      "rating": {"priority": true},
      "start-home": {"everyone": true},
      "duration-variable": {"synthesize": true}
    }
  }
}
```

Это пример параметров, а не результат измерения. Для пересчёта остатка указываются `plan_id`, его `expected_version` и `kernel.from_scratch: false`. `args.plugins` задаёт набор, `args.settings` - настройки; ограничения деплойера сохраняются. `args.events` содержит ID событий дня либо тела `{id, at, kind, data}`. В `args.variants` передаются слои `{plugins, settings}` поверх общих параметров. Варианты события имеют общие `basis`, `parent_id`, `group_id` и события; черновые изменения становятся состоянием дня при выборе варианта.

Ответ - `Operation` с `id`, `kind`, `actor`, `state`, `progress`, `message`, `result`. Статусы: `running`, `done`, `failed`, `cancelled`.

- `GET /api/operations/{operation_id}`: текущее состояние.
- `POST /api/operations/{operation_id}/cancel`: запрос отмены.
- `GET /api/notifications?since=...`: уведомления о завершении.

У завершённого расчёта `result` - строка JSON с `Committed`, её нужно разобрать отдельно. Внутри находятся `plan_id` и `version` рекомендуемого варианта, в `result.plans` - ID всех вариантов. Их расписания читаются запросом `kernel.plan`. Получение результата операции не равнозначно выбору плана командой `kernel.select`.

Другой зарегистрированный пример: `POST /api/operations/emergency-stress.run`, параметры проверки в `args`. Результат читается через `emergency-stress.report`; сам проверяемый выбранный план остаётся рабочим.

## Модели чтения

`POST /api/queries/<name>` принимает объект аргументов непосредственно, без `CommandCall`, `name` и `request_id`. Реестр ядра: [read/__init__.py](../backend/planner/kernel/runtime/read/__init__.py).

| Имя | Аргументы | Ответ |
|---|---|---|
| `kernel.day` | `{day_id, at_s?}` | Фактическое состояние и исполнение на секунду дня |
| `kernel.plan` | `{day_id, plan_id?}` | План, расписание, метрики, нарушения, неназначенные заявки, история правок |
| `kernel.paths` | `{day_id, plan_id?}` | Линии пути и объезды |
| `kernel.field` | `{day_id, since_s?, limit_per_engineer?}` | Отметки с поля |
| `kernel.tree` | `{}` | Папки, дни и планы, включая `recommended` |
| `kernel.compare` | `{a, b, shift_min?}` | Различия показателей, визитов и нарушений планов A и B |
| `kernel.card` | `{day_id, plan_id?, order_id?, engineer_id?}` | Объяснения заявки, инженера или всего плана |
| `kernel.settings` | `{}` | Настройки и обязательный состав |

Без `plan_id` запросы плана и пути используют выбранный план дня. Для сравнения с рекомендуемым вариантом передайте его ID в `a`, другой ID в `b`. `kernel.plan` описывает снимок расчёта, `kernel.day` - текущее исполнение; их ревизии и признаки заморозки не следует считать тождественными.

Плагинные запросы идут тем же маршрутом. `day_id`, `plan_id`, `at` задают контекст, остальные поля - аргументы обработчика:

| Имя | Предметные аргументы |
|---|---|
| `rating.engineer` | `{engineer_id}`: средняя оценка, число отзывов, сглаженный балл, класс, источник |
| `rating.tiers`, `rating.priority` | Без дополнительных полей |
| `duration-variable.factors`, `duration-variable.scaled` | `{order_id}` |
| `execution-facts.completion` | `{order_id}` |
| `recommendations.nearest` | `{order_id, limit?}` |
| `engineer-link.me`, `engineer-link.presence` | Без дополнительных полей |
| `emergency-stress.report` | Без дополнительных полей, в контексте проверяемого плана |

## Импорт и служебные данные

`POST /api/imports/{key}` принимает файлы multipart в поле `files`, необязательный `day_id` в строке запроса и возвращает операцию. Например, `data-beeline.scenario-json` импортирует сценарий; без `day_id` создаётся день. Регистрации: [data_beeline/__init__.py](../backend/planner/plugins/data_beeline/__init__.py). `field-sim.jsonl` импортирует и экспортирует записи демонстрационного повтора дня.

`GET /api/exports/{name}?day_id=...&plan_id=...&lang=ru` отдаёт зарегистрированную выгрузку. `GET /api/plugins?plan_id=...` возвращает манифесты, состояния и причины отключения; `GET /api/i18n/{lang}?plan_id=...` - доступные словари. Отсутствие требуемого маршрутизатора ядра при ошибке запуска отражается в серверном журнале, см. [api/kernel.py](../backend/planner/api/kernel.py).

## Данные с поля и ссылка инженера

[Field-http](../backend/planner/plugins/field_http/intake.py) принимает `field-http.push` без привязки к плану. Каждый элемент `events` имеет один из видов:

```json
{"type":"position","engineer_id":"<engineer_id>","at_s":0,"lat":55.75,"lon":37.62,"carrier":"person"}
```

```json
{"type":"status","engineer_id":"<engineer_id>","order_id":"<order_id>","status":"departed","at_s":0}
```

Допустимые статусы: `departed`, `arrived`, `started`, `finished`, `interrupted`; носитель координаты - `person` или `car`. Эти координаты и время служат только примером формы пакета. Повторы фактов учитываются без повторного применения. Неверный элемент отклоняет пакет.

`POST /api/intake/field-http.tracker` принимает тело `{device, points:[{time, lat, lon}]}` и требует Bearer-токен устройства. `time` - ISO 8601 либо секунды эпохи; преобразование в день использует `day.timezone`, по умолчанию `Europe/Moscow`. Данные другой даты учитываются как `outside`. День задаётся параметром URL `?day_id=<id>`. Инженер из токена должен присутствовать в этом дне. Без `day_id` принимается только единственный текущий день сервера; при нескольких текущих днях запрос отклоняется.

[Engineer-link](../backend/planner/plugins/engineer_link/systems.py) использует настроенный `link_base` с `http://` или `https://`, а при пустом значении берёт адрес текущего HTTP-запроса. Деплойер может задать `secret` длиной не менее 32 символов. Если `secret` пуст, `secret_of()` автоматически создаёт и затем читает постоянный файл `secret` в каталоге кэша плагина; при создании задаются права 0600. Если настроенный секрет слишком короткий либо постоянный секрет не удаётся получить, выдача ссылки отклоняется. `engineer-link.issue` возвращает в `Committed.result` поля `engineer_id`, `url`, `issued_at`. Ссылка имеет вид `/?page=engineer-app.day&engineers=<id>#token=<token>`. Новая выдача заменяет привязку, `revoke` отзывает её. Клиент передаёт токен в Authorization; разрешены полевые действия только за своего инженера. Отдельного входа с паролем в демонстрации нет. Страница `engineer-app.day` зарегистрирована во frontend-плагине [engineer-app](../frontend/src/plugins/engineer-app/index.ts) и показывает день и навигацию инженера по ссылке устройства.

## Прежний API

Полный контракт с телами запросов, значениями по умолчанию, ответами и SSE восстановлен в [api-legacy.md](api-legacy.md). Он остаётся отдельным API над `planner/core`, см. регистрации в [api/app.py](../backend/planner/api/app.py):

- `/api/scenarios`, `/api/reference`, `/api/scenarios/upload`: данные и справочники;
- `/api/plans`, `/api/plans/jobs`, `/api/plans/jobs/{job_id}/events`: расчёт и поток SSE;
- `/api/plans/{plan_id}/events`, `/manual`, `/select`: события и ручная работа;
- `/api/plans/{plan_id}/candidates/{order_id}`, `/nearest/{order_id}`, `/explain/{order_id}`: допустимость и объяснения;
- `/api/plans/{plan_id}/geometry`, `/api/geometry/legs`: линии карты;
- маршруты отзывов, сложности, стартов и восстановления в [api/stage2.py](../backend/planner/api/stage2.py);
- `/api/saved` и дочерние маршруты: прежние именованные сохранения.

Суффиксы `/manual`, `/select`, `/nearest` относятся к указанному пути плана. Нельзя передавать прежний `PlanParams` вместо настроек плагинов ядра или считать ID двух хранилищ взаимозаменяемыми. Результат приёмки ядра не является проверкой прежних HTTP-маршрутов интерфейса.
