# Подводные камни исследования

Документ на русском по явному запросу пользователя и правилам проекта.

Записи в формате: симптом, причина, что делать.

- OR-Tools отсекает заявки, которые не может выполнить никто (`prefiltered`), и не включает их штраф в свою стоимость. В выгруженной задаче такие заявки остаются с пустым `allowed`, а `bridge.py` в стоимость их штраф не включает, чтобы числа совпадали. На четырёх участках таких заявок сейчас нет.
- В i5-1240P четыре производительных ядра и восемь энергоэффективных. Прогон, попавший на E-ядро, делает заметно меньше итераций за то же время. Сравнения по реальному времени при восьми и более параллельных прогонах надо читать как нижнюю оценку качества для Rust и OR-Tools одинаково; сравнивать по числу итераций или повторять ключевые точки поодиночке.
- В `worktree` каталог `tmp/` показывается как неотслеживаемый: в основной копии его скрывает локальное исключение, которое сюда не распространяется. Не добавляйте `tmp/` в коммиты, используйте явные пути в `git add`.
- Субагент видел частично записанные файлы эталона OR-Tools, пока шли прогоны на 300 с, и решил, что части файлов нет. Сначала дожидайтесь конца эталона, потом давайте его как опорные данные.
- В цели `min_engineers` решатель на Rust иногда застревает на 11 инженерах с меньшим покрытием, хотя 12 инженеров и на одну заявку больше дешевле (плата за инженера 100 000 против штрафа за заявку от 1 000 000). Разные seed дают разный исход.
- `worktree` не содержит `AGENTS.md`, `CLAUDE.md` и `tmp/docs/`, они не отслеживаются Git. Их нужно скопировать из основной копии руками, а `.venv` создать заново через `uv sync --extra dev`.
- Корневая LP-оценка в `vrp-bound` слабая из-за огромных штрафов за пропуск: на yugocentr `min_distance` в корне 193 тысячи, после ветвления 1.18 миллиона. Смотрите `lower_bound`, `nodes` и `proven_optimal` в выводе, а не `root_lower_bound`.
- MIP только по корневому пулу столбцов даёт плохие планы (vostok `min_engineers` 14.4 миллиона против 13.3). Передавайте `--init` с хорошим решением.
- Crate `highs` собирает HiGHS из исходников, нужны `cmake` и `clang`. Первая сборка долгая, дальше 10-15 с. Для добавления столбцов нужен `ColProblem`, у `RowProblem` нет `add_column` с коэффициентами строк. В главной задаче presolve выключен, иначе двойственные оценки непригодны.

- При запуске из основной копии сестринский worktree `lct-task3-vrp-rs` доступен для чтения, но не включён в writable_roots. Сборка, журналы, экспорт и изменения там требуют `exec_command` с `require_escalated`; разрешение на исследование не расширяет песочницу само по себе. Не переносите работу в основную копию ради обхода.
- `ps` внутри обычной песочницы показывает только процессы текущего PID namespace и не доказывает отсутствие нагрузки на хосте. Для измерений записывайте `uptime`, а список процессов проверяйте в разрешённом исполнении на хосте.
- Актуальный Clippy Rust 1.98 выдаёт предупреждения на старые формы `map_or(true, ...)`, проверки остатка и индексные циклы; исходные девять тестов проходят, но это не означает прохождение A1. Сырые диагностики сохранены в `reproduction/clippy-rs.log`.

- Бюджет `--time 0.2` в исходной версии исполнялся около 0.502 с: минимальная эпоха была 0.5 с. Теперь общий дедлайн учитывается независимо от эпох и включает загрузку и построение. Проверка малой задачи проходит; большие задачи и перегрузка требуют отдельного A4.
- Профиль perf здесь снять нельзя: исполняемый файл отсутствует. Установленный Valgrind поддерживает Callgrind; используйте фиксированный бюджет итераций и отдельные файлы профиля. Inclusive-доли функций перекрываются, их нельзя складывать.
- Цена overflow-checks и проверок остановки заметна в горячем цикле. Сравнение старого бинарника и безопасного одновременно меняет несколько механизмов; цену только переполнения измеряйте на двух сборках одного кода с разной настройкой профиля, а планы сравнивайте непосредственно, без контрольных сумм.

- A4 может пройти отдельный sweep и затем провалиться в часовом A7: один из прогонов f29d8b4 завершил поиск за 1.0001 с, но процесс за 1.7188 с. После дедлайна write_atomic делал fsync; /proc показывает ожидание журнала файловой системы, а контролируемая задержка только fsync воспроизводит нарушение. Атомарная видимость требует записи временного файла и rename, но не принудительной долговечности через fsync. Точная причина исходного редкого сбоя остаётся неопределённой. Сохраняйте полный вердикт A4 открытым до проверки исправленной сборки; доказательства в trust/deadline-911/.
- Стенд A7 сам накапливал память, удерживая RSS каждого прогона и опорные записи во время часа. Это мешает проверить отсутствие роста всего конвейера, даже если отдельные процессы Rust стабильны. Загружайте и освобождайте весь фиксированный train-каталог до измеряемого часа, сохраняйте отдельный warmup.json; во время часа записывайте JSONL и агрегируйте его после окончания. Прогрев не засчитывается в 3600 с, успешная короткая проверка не закрывает A7.

- Исправлено в 66324ed: sync_all удалён из write_atomic, запись и атомарный rename сохранены; накопление статистики A7 перенесено за измеряемый интервал с отдельным прогревом. Регрессии проходят. Общие A4/A7 требуют полных повторов, это не основание объявлять их закрытыми.

- В этой WSL2 lscpu показывает восемь виртуальных ядер с двумя логическими CPU на каждом, MAXMHZ недоступен. Это не раскрывает распределение по четырём P и восьми E физическим ядрам i5-1240P. Не называйте affinity 0-3 привязкой к четырём P-ядрам: в видимой топологии это два виртуальных ядра. Для четырёх разных видимых ядер подходят 0,2,4,6, но физический класс всё равно не доказан. Сравнивайте последовательно, записывайте uptime и точную affinity.

- После удаления накопления статистики RSS стенда A7 ещё рос. Отдельный replay показал удержание строк в Pydantic model_validate_json; обычный GC его не убирал. Замена загрузки Scenario на json.loads плюс model_validate сохранила model_dump для всех 2009 сценариев и убрала основной участок traced-live. Кэш Pydantic ограничен: включение tracemalloc после прогрева делает замену ранее нетрассируемых записей похожей на утечку. Не переносите RSS инструментированного процесса на обычный час и не закрывайте A7 по короткому replay; нужен полный новый час без трассировки. Диагноз и проверка эквивалентности: trust/soak-memory-diagnosis-66324ed/.

- Сохранённый lower_bound с proven_optimal=false может быть корректным, но флаг сам по себе не доказывает ни корректность, ни ошибочность оценки. Здесь отчёт не сохраняет происхождение оценок каждого узла, а column_generation использует lp.objective при объявленной сходимости. До аудита pricing/cuts не выводите несовместимость критериев из старых чисел. Условная записка: diagnosis/criteria-compatibility/certificate.md.

- В pricing инструмента vrp-bound нельзя очищать память посещений и чётность cuts по непосредственному reach: forced arc может вести к заявке cut через промежуточную заявку, а visited-биты уже исключены из reach. Отдельные регрессии воспроизводят неправильную приведённую стоимость и повтор в exact_ng=None. Added=0 не сертифицирует сходимость при ограничении числа возвращённых маршрутов: при cap0 выявлена граница 100 вместо оптимума 10. E8 сохраняет память/чётность, проверяет uncapped minima и публикует лагранжеву оценку; реальные исторические bounds надо повторить. Сырые случаи: diagnosis/bound-pricing/.
- Cargo test с --exact требует полного имени модуля и теста; короткое имя может завершиться успешно с нулём проверок. Сверяйте running N tests и итог, не только код возврата. В E8 неверный фильтр замечен и заменён полным именем, итоговый журнал содержит один реально пройденный тест.

- Input-only прогрев всего каталога не гарантирует прогрев evaluate/model_cost и сериализации JSONL: dbfc6a2 прошёл все функциональные проверки часа, но RSS стенда вырос ещё на2186 КБ между опорными медианами. Replay без tracer показал рост RssAnon и положительные и отрицательные шаги больших случаев, без удержания моделей. Точный аллокатор неизвестен; не называйте это исправленной утечкой. Следующий зарегистрированный опыт полностью прогревает фиксированный каталог по обеим целям до часов, сохраняет отдельные результаты и не подбирает длительность по RSS. Источники trust/soak-memory-diagnosis-dbfc6a2/ и trust/full-workflow-warmup-design/protocol.json.

- Mock subprocess, который сам создаёт output.parent, скрывает реальную ошибку интеграции: Rust write_atomic ожидает существующий каталог и возвращает ENOENT. Стенд создаёт каталог до запуска, mock только проверяет его существование; ключевой путь подтверждайте узким запуском настоящего бинарника. Сырые примеры trust/full-workflow-warmup-design/integration-missing-parent.json и integration-real/.

- В read-only подготовке C worker сначала сослался на backend основной копии, которая на50 коммитов новее sibling. Ранние строки solver совпадали и скрыли ошибку происхождения, но lunch и line numbers отличались. Root заметил абсолютные ссылки, worker перечитал только sibling и заменил описание. Все будущие контракты проверяйте явным workdir/абсолютным путём; не переносите выводы о main на исследовательский эталон. Исправленная записка c-preparation/contracts.md в runtime.

- RSS Python после полного прогрева может расти из-за свободной памяти libc, а не живых моделей: нативный replay5a52430 дал плюс1708032 байта heap и плюс1706220 reported-free при стабильных27 pymalloc arenas. RSS и malloc_info не взаимозаменяемы, короткий replay не закрывает часовой критерий. Не добавляйте malloc_trim, RSS tolerance или адаптивный прогрев ради прохождения. Уточняйте процесс и время жизни в контракте A7 до следующего часового запуска; свежие CLI не проверяют долговременные утечки одного Rust-процесса. Источник trust/soak-native-memory-5a52430/.

- Exec-сессии native subagents могут быть доступны только создавшему их агенту: root write_stdin(session17127) вернул Unknown process id, хотя worker успешно опросил ту же сессию, а3OSPID были живы. Не перезапускайте опыт из-за ошибки наблюдения. Сохраняйте исходную сессию у worker, наблюдайте конкретные /proc PID и terminal receipt из root; передавайте итоговый drain обратно владельцу сессии. Пример trust/native-hour-2db5502/.

### PID хоста не виден в обычном sandbox

Симптом: ps -p и /proc/PID внутри обычного sandbox не находят процесс разрешённого host запуска, но raw-файлы обновляются и original exec session остаётся живой. Причина: разные пространства процессов. Проверять конкретные PID через тот же разрешённый host режим require_escalated, в котором выполнялся запуск; отсутствие PID в sandbox не является завершением, нельзя перезапускать опыт на этом основании. Терминальное состояние брать из original session и runner receipt. Обнаружено2026-10-02 на native-hour-2db5502, исходный час сохранён.

### Разрешение symlink Python выводит запуск из venv

Симптом: prereg argv после Path.resolve(.venv/bin/python) указывает на установленный интерпретатор в ~/.local/share/uv вместо виртуального окружения. Причина: resolve раскрывает symlink; прямой запуск полученного пути не сохраняет поиск pyvenv.cfg sibling venv. Передавать буквальный абсолютный .venv/bin/python без resolve, а данные и бинарник можно разрешать отдельно. Перед длительным запуском проверить sys.executable и planner.__file__ тем же interpreter. Обнаружено и исправлено до первого A2 solve4b03d79, исходный протокол и коррекция сохранены.

### Относительный venv-путь зависит от cwd raw-прогона

Симптом: запуск .venv/bin/python с cwd диагностического raw-crate даёт rc127 до начала runner/solve. Причина: .venv расположен в корне worktree. Всегда передавать абсолютный буквальный путь worktree/.venv/bin/python без resolve symlink; cwd можно выбирать отдельно. Первый ошибочный вызов не считать solve или повтором эксперимента. Обнаружено2026-10-02 в native-heap-short-4b03d79; последующий единственный реальный запуск сохранён с PID и terminal receipt.

### Лишний haversine расчёт перед сохранёнными матрицами

Симптом: после фиксированного прогрева Python RSS и свободный запас libc могли расти при повторной проверке сохранённых результатов. Причина-кандидат: make_geo(travel_data) создавал полную haversine матрицу в TravelModel, которую немедленно заменял сохранёнными distance/time. Исправлено в коммите fix avoid recomputing provided travel matrices: путь готовых матриц использует обычный TravelModel с пустыми точками и затем задаёт настоящие точки и матрицы; генерация безtravel_data сохранена. Парный replay сохранил все3702результата и уменьшил давление на libc в короткой серии, но отсутствие роста за час ещё не доказано. Не принимать короткий replay за A7 и не заявлять speedup по одной последовательной паре, особенно безCPU pin/load.


## Scoped threads и поздний TLS Drop

2026-10-02 UTC, Rust1.98.1. Симптом: native heap-hour дал четыре immediate post-drop точки +152байта/+3блока, следующая точка и конец снова baseline. Автоматическое завершение std::thread::scope ждёт основной функции потока, но может вернуть управление до завершения TLS-деструкторов; ScopedJoinHandle::join ждёт полное завершение. Синтетический контроль воспроизвёл эту семантику, однако32повтора исходных задач не повторили отклонение, поэтому точная причина четырёх эпизодов не доказана.

При требовании полного освобождения ресурсов сохранять scoped handles и явно join, с падающей регрессией до правки. Не лечить замер ожиданием до baseline, допуском или повторением до удобного результата. Не объявлять синтетические32/48/72байта теми же аллокациями решателя. Источник runtime/runs/2026-10-02-rust-vrp/trust/native-heap-transients-4cc0623/{protocol,tls-control,analysis}.json. Tracked исправление пока не принято; исходный failed hour сохраняется.


Гарантия полного завершения потока исправлена локальным коммитом fix await complete island thread shutdown: все scoped handles явно join до чтения leader. Регрессия общего production helper упала до правки и прошла после неё. Причина четырёх исходных dHAT эпизодов по-прежнему не доказана; их failed acceptance не снимается этой регрессией. Raw receipts: trust/scoped-join-fix-4cc0623/.


## Схема строк часового Python-стенда

2026-10-02 UTC. Warmup строки содержат phase, threads и iters на верхнем уровне; measured soak строки их не содержат. В последнем случае параметры проверяются по command и сохранённому output.params. Не требовать отсутствующие поля в независимом аудиторе. Measured references также имеют временной бюджет и A4, хотя тип записи отличается от обычного measured. Несоответствия найдены и исправлены до запуска терминального аудита в trust/soak-audit-preparation-4cc0623/schema-amendment.json; исходный стенд и час не менялись.

Для raw runner try/finally должен охватывать Popen и запись launch, а сигнал во время Popen откладывается до получения owned PID. Иначе исключение до входа в finally может оставить дочернюю группу без очистки. До новых запусков оболочки исправлены в native-heap-hour-next-preparation/amendment.md и full-a2-1acc098/runner-amendment.json. Это проверка жизненного цикла до запуска, а не доказательство такого сбоя в уже завершённых часах.


## Немедленный /proc probe после Popen

2026-10-03 UTC. Симптом: raw realpath worker прочитал пустой /proc/<child>/cmdline сразу после Popen и остановил процесс до получения решения. Причина exec-переход или ранний exit не доказана: драйвер не сохранил состояние перед kill. Не считать пустую командную строку доказательством неверного бинарника или естественного завершения. Перед проверкой cmd/env использовать заранее ограниченное наблюдение того же PID, включать его в whole time и сохранять контекст отказа. Исходный failed setup сохранять отдельно, не повторять ту же команду до удобного результата. Источник trust/python-memory-realpath-preparation-1acc098/. Поправка пока подготовляется, не объявлена проверенной.


Поправка raw observer проверена2026-10-03UTC: единственная исправленная попытка trust/python-memory-realpath-attempt2-1acc098 завершила48/48запусков; root-audit.json подтвердил каждый exact argv/env/starttime/PGID/affinity и все выходы. Исправлен setup наблюдения, не доказана причина первого пустогоcmdline. Ограниченное ожидание 50 мс включены в whole time; первый failed run сохранён.


## Каталог результатов native heap-hour создаёт драйвер

2026-10-03UTC. Симптом: первый static native запуск вернул Cargo101 и File exists до первого запроса. Причина: raw подготовка создала outputs/,а driver делает create_dir(outputs),не create_dir_all. Guard ошибочно требовал существующий пустой каталог. Подготовка должна оставлять outputs отсутствующим,guard должен отклонять любой существующий outputs. Failed setup сохранять; исправлять в свежем raw каталоге. Драйвер использует env!(CARGO_MANIFEST_DIR),поэтому compiled test привязан к каталогу сборки,смена cwd не перенаправит результаты. Ни прежний failed setup,ни новый compile-only build не считаются часовым гейтом. Источник trust/native-heap-hour-static-1acc098/{run.log,runner.json}; исправленная попытка готовится отдельно.


Исправленная подготовка native-heap-hour-static-attempt2-1acc098 проверена фактическим запуском02:52:27UTC: outputs отсутствовал,драйвер создал каталог,12warmup завершены и измеряемый час начался. Source Rust не изменён; поправка касается ownership каталога в raw launcher/runner. Это подтверждает setup исправление,но не прохождение A7 памяти. Первые failed artifacts остаются на месте.


## Старый запрос после compact

2026-10-03 UTC. Симптом: уже выполненный запрос остановки для WSL был воспринят повторно после compact, несмотря на сводку о выполненной паузе и возобновлении goal. Лог содержит один реальный запрос 01:46:59 UTC и его retained запись после compact 03:27:02 UTC. Причина: восстановленное user сообщение ошибочно принято за новое; повторная пауза была лишней. Читать summary и актуальный goal как состояние работы, не исполнять завершённые или superseded retained запросы. Пользователь добавил правило Compaction and retained messages в глобальный AGENTS.md; это защита интерпретации, не удаление записи из истории. Новая объединённая goal явно возобновлена пользователем.

## Схемы отдельных A7 receipts

Симптом: новый raw preflight ошибочно объявил prerequisites false, проверяя generic passed в audit.json. Python auditor использует functional_audit_passed; native auditor использует status=passed_recorded_checks; ручной root-memory-decision.json каждого гейта имеет criterion=A7 и passed. Старый prereg protocol passed:false не обновляется задним числом. Проверять actual terminal runner, соответствующий полный audit и отдельное ручное решение по их реальным схемам; сохранять прежние ошибки checker отдельно. Исправлено в raw preflight-20261003-resumed-reviewed.json до первого static A2 solve.


### Полнота сборки Lean и реальные поля Metrics

Симптом: lake build с единственным defaultTargets=[VrpPilot] не проверял отдельные Failure/Bounds/Objectives/AxiomAudit/linkage. Причина: Lake не добавляет остальные targets автоматически. Исправлено до приёмки: перечислены все принятые компоненты, отдельно сохранён аудит аксиом всех теорем. Проверять target list в build receipt.

Симптом: достижимый counterexample имел unassigned=0 при 65/64 пропущенных заявках. Причина: witness tool передавал пустой список в metrics.compute. Исправлено построением настоящих Unassigned; исходный raw сохранён, узкий повтор доказал неизменность comparison/cost/proof полей. Даже если is_better использует только три поля, полная публикуемая Metrics должна быть корректной.

### Версия руководства Lean и чтение больших raw файлов

Для установленного Lean 4.34.1 patch URL руководства возвращает 404; опубликована minor-версия 4.34.0. Указывать это различие и сверяться с точным установленным исходником. Не приписывать latest руководство установленной версии автоматически.

Raw witness содержит полные матрицы и может занимать сотни тысяч токенов. Не выводить его целиком через cat: читать нужные поля JSON скриптом, полные матрицы оставлять на диске.

### Cargo.lock и штатный протокол зависимостей

Auto-review сначала отклонил выравнивание Cargo.lock адаптера, приняв registry checksum за внутренний учёт. Исключение AGENTS.md для существующего release/download protocol применимо к штатному lockfile. После проверки одинаковых manifests и назначения lockfile в официальном Cargo Book то же действие явно повторно проверено и разрешено. Не обходить отказ другим способом; не вычислять и не сравнивать checksum для внутреннего учёта.


### Cargo target-dir измерительного адаптера и формат назначения

Первый пилот запустил старую копию binary из raw target, хотя cargo build обновил source target. CLI запускаемого файла не поддерживал --clock-ticks. Исправлено сборкой напрямую в новый raw target-dir и проверкой --help точного run binary. Source review и успешный build другого пути не подтверждают исполняемый артефакт. Failed raw сохраняется, исправленный запуск регистрируется отдельно.

Solution::to_assignment возвращает Vec пар, и json!(Vec) даёт массив. Product CLI преобразует эти пары в serde_json::Map. Измерительный wrapper должен повторять именно выходной контракт объекта engineer→orders; проверять тип назначения вместе с реальным вызывающим кодом до solve.

### Поисковый лимит и полный Python-запрос

У Rust CLI дедлайн начинается до загрузки, у Routing time limit после подготовки модели. Одинаковое число секунд аргумента не означает одинаковый поисковый бюджет. Изолированный адаптер перенёс только экспериментальную границу после Problem::new; исходный CLI/A7 не менялись. Также отличать окончание solve, сохранение проверенного плана и полную границу сериализации/release. CPU дочернего процесса не объявлять CPU чистого поиска.


### cargo fmt следует за импортированными исходниками

2026-10-03 UTC. Симптом: форматирование isolated bound adapter изменило четыре исходных файла vrp-bound вне назначенной области. Причина: cargo fmt рекурсивно проходит модули с #[path]. Worker сохранил полный diff и прежние копии в raw bound-certificate, восстановил только собственные форматирующие правки из HEAD и подтвердил прямое равенство байтов. Изменений core vrp-rs не было; solve не запускался. Для таких адаптеров форматировать только собственный файл через rustfmt --config skip_children=true, затем проверить scope diff. После восстановления пересобрать связанный адаптер; ранее собранный артефакт не считать подтверждением текущего source.


### Полные Metrics и soft deadline больших bounds

Стенды B передавали [] в metrics.compute и показывали unassigned0 при пропущенной YC-004. Исправлено прямыми MANUAL Unassigned после validated route IDs; оба helper проверены на одном saved train плане без поиска. Не добавлять diagnose_all ради счётчика metadata: это меняет workload и назначение проверки. Новую кампанию замораживать с исправленным harness; old frozen receipts не переписывать.

B vrp-bound soft600с может занять894.7с из-за незавершённого pricing. Не перезапускать и не выдавать null нижней оценки за zero или LP objective: serde_json сериализует -inf как null. MIP incumbent допустим независимо от наличия строгой границы. Поле proven_optimal у floating solver само по себе не certificate; малый Lean certificate не переносится на большой экземпляр.


### Верхняя оценка времени не является первым достижением качества

Симптом: B3 helper объединяет process elapsed всех строк в time_to_quality_bound, включая final plans, не достигшие цели. Rust history сохраняет только scalar cost, без intermediate Metrics. По final result можно доказать достижение обоих targets не позже окончания процесса; нельзя восстановить первый product hit или доказать его отсутствие по плохому final plan. В новых aggregates выделять demonstrated upper bounds и final-target-not-demonstrated/unknown-first-hit. Не называть неизвестное достижение строгим right censoring и не принимать B5 по разности верхних оценок. Tight solver caps отсчитывать для настоящего solver subprocess, отдельно от Python imports/validation worker.


### RoutingModel удерживается через Python callback

После fixed24calls в обоих diagnosticarms weakrefs показывают24live RoutingModel и24live callbacks, даже после единственного end-GC; SearchMonitor wrappers естественно уничтожены. В untraced libcoccupied uordblks/hblkhd растут, fordblks почти неизменен. Нельзя объяснять такой результат одним свободным резервом аллокатора или исправлять его forcedGC/trim/restarts. Официальный v9.15 SharedPyPtr и захват routing поддерживают ownership-cycle объяснение, но причинный weakcapture опыт ещё отдельно проверяется. Сохранять actualhour12GiBresourceabort как incomplete, не выдаватьпромежуточные requests за полный час; фактический completedprefix2441 отдельно прошёл rootfreshaudit. Backend исходным промптом разрешено менять только на C, поэтому минимальный фикс до отдельного разрешения держать как unapplied research artifact.


Причинный опыт проверен2026-10-03UTC: uncaptured routing_owner плюс routing=weakref.proxy(routing_owner) освободили24/24models иcallbacks без явногоGC, все24plans freshvalid и18measuredpairs equal. Strong owner обязан жить через pending progress и извлечение assignment/status; нельзя заменить routing на временный proxy без локального владельца. Runtimeprogress/lunch/events этим24arm не проверены. Patch пока unapplied, до C требуется пользовательское исключение исходногоaction_safety; finiteRSS90564→90724KiB не часовая приёмка.


Причина удержания исправлена в sibling backend commit1984a9b после явного пользовательского before-C разрешения. Применён только ранее испытанный weak capture patch; actualsolve полностью равен runtime-tested variant. Узкий дополнительный strong/weak probe6calls подтвердил actualprogress, FinishCurrentSearch, lunch и previous/starts; source и6payloads freshrootchecked. Основная рабочая копия неизменна. Исправление не объявляется часовым verdict: новый fullpair ещё должен завершиться на прежнем3972cohort/12GiBcap, rawoldabort сохраняется.


### Пути generated heldout в continuation

4 октября 2026. Симптом: generated heldout jobs `03610` и `03612` завершились `rc1` до появления solver result. Frozen requests сохранили старый буквальный путь `b-full-telemetry-recovery/frozen/dataset`, тогда как worker разрешал dataset относительно `b-full-telemetry-parallel-continuation/frozen/dataset`. Причину в символической ссылке не установили. Сохранять обе неудачные попытки; не считать их solver failures или quality results. Reviewed path adapter согласовал request path и dataset root и проверил фактические входные bytes в solver и validator consumers. В первой root-accepted попытке `03610`-`03613` обработана одна generated case `00040`: два objective по двум solver, четыре jobs/results и только два Rust results. Обе Rust выдачи feasible, validation/cost parts согласованы, шесть process receipts приняты и два Rust checkpoint durable. Это подтверждает исправление контракта только на одной case; вся оставшаяся heldout сетка ещё не принята. Generated trace в этом контракте неактивен, поэтому replay для этой case не запускался и не требуется.

### Терминальная проверка многопоточного owner

Для live child snapshot чтение только `/proc/<owner>/task/<owner>/children` недостаточно: файл относится к главному потоку и может быть пустым, пока child запущен другим потоком owner. Объединять `/proc/<owner>/task/*/children`. Для terminal cleanup проверять зарегистрированные owned PID identities и process groups; один нулевой main-thread count не доказывает отсутствие всех потомков. В continuation `92072` root terminal observation подтвердил отсутствие 3978 зарегистрированных PID identities и групп.


### File-based lifecycle import и его source guard

2026-10-03 UTC. Симптом: новый обычный import co-located telemetry_integration внутри b_campaign.owner не находился бы при existing telemetry.owner::load_lifecycle через importlib file spec. Причина: загрузка файла не добавляет его соседний каталог в sys.path. Исправлено source-only explicit co-located file import; shared64 owner дополнительно guards оба actual dependency файла в probe и prepare. Не менять sys.path глобально и не считать сохранённый owner.py достаточным guard после появления co-located dependency. Actual import/clock/runtime проверка ещё отложена до terminal часа.

### Accounting файлов, записанных владельцем после child

2026-10-03 UTC. Симптом: cached storage accounting при обходе только active child scopes пропускал validation-overhead.json и generated OR validation row, которые owner пишет после финального child scan. Причина: следующий child уже относится к другому каталогу. Исправлено source-only явной accounting проверкой после этих writes и fresh full scan завершённой preparation. During-child polling обходит только known growing scopes; полного rglob на каждом poll нет. Threshold наблюдаемый, не quota: возможный overshoot записывается, его нельзя выдавать за гарантированную файловую границу. Runtime проверка остаётся открытой.

Обе source-only причины выше исправлены в локальном commit c48904d. Actual import, clock и storage runtime ещё не проверены; отметка об исправлении исходников не означает runtime acceptance.


### Конкурентный lifecycle: signal lock и durable реестр

2026-10-04 UTC. Source review нашёл достижимый deadlock: signal handler вызывает cancellation под тем же non-reentrant registry lock, который может держать основной поток во время clock probe или storage snapshot. В новых ignored исходниках исправлено использованием RLock; clock/storage/account locks не удерживаются при ожидании child, каждый owning lane самостоятельно reaps и очищает свою PG, все группы используют общий резерв 10 с. Два p1 child могут породить два дополнительных replay linkage child: предел двух direct children нельзя называть пределом всех descendants. Отдельные actual argv/environment/clock receipts linkage descendants по-прежнему отсутствуют.

Запись JSON через write без fsync не подтверждает durable реестр после перезапуска WSL. Исправлено в source-reviewed adapter: fsync launch/terminal файлов и `owned-processes`, а при первом создании каталога также его parent OUT. Финальный paired clock sample снимается перед сериализацией retained deadlines, иначе sample может ужесточить границу после записи её старого значения. Это исправления исходников; root runtime review нового сегмента ограничен первыми четырьмя заданиями, 12 accepted process receipts и четырьмя linked replay/checkpoint/order, без утверждения о всей кампании. Cancellation/deadlock и сохранение реестра после crash этим batch не испытывались. Source guard должен включать фактически импортируемые CLOCK_PREP continuation/audit и leaf audit helpers, а не только новые три файла; временные `/tmp` пути не используются как обязательные source dependencies.

Источник: [source review и reviewed copies](../../runtime/runs/2026-10-04-rust-vrp/b-parallel-continuation-preparation/root-continuation-source-review.json), [ограниченная first-batch приёмка](../../runtime/runs/2026-10-04-rust-vrp/b-parallel-continuation-preparation/root-first-batch-acceptance.json). Намеренный terminal handoff не принимает прерванный child rc0: для исторической attempt 1 задания `02262` нет accepted boundary/evaluate/replay/checkpoint. Сохранять все прежние durable результаты и failed attempt, новую попытку запускать с прежним budget/cap после фактической подготовки, не сбрасывая часы и offline charge.


### Compile environment отдельного crate с телеметрией

05.10.2026 UTC. Симптом: offline release builder завершился rc1 из-за `env!(VRP_TELEMETRY_BASE)` в `telemetry.rs:238` и `:239`. Причина: принятый source-map crate использует compile-time переменную, которую новый builder не передал. Что делать: сохранять provenance относительно точного instrumented baseline и его внешнего source-map, передавать прежнюю compile environment и не считать ошибку новой конфигурации доказанной ошибкой baseline. В третьей попытке environment исправлена и наблюдена actual; offline release compiler завершился rc0. Root принял только compiler stage, runtime и цена публикации ещё не проверены. Источник: [attempt1 terminal observation](../../runtime/runs/2026-10-04-rust-vrp/b-global-publication-candidate-preparation/root-build-attempt1-terminal-observation.json).

### Отдельный durable реестр для каждой стадии lifecycle

05.10.2026 UTC. Симптом: attempt2 быстро завершилась rc1, а `owned_processes_terminal=false` остался в памяти при фактически отсутствующих PID/PG. Причина: повторное использование `HERE/owned-processes` и index0 столкнулось с прежним x-create launch; terminal collision в unregister скрыла launch collision. Что делать: выделять уникальный output и реестр для каждой стадии, сохранять обе ошибки и проверять живые PID identities/PG по actual root observation. Устаревшее in-memory поле не доказывает live process. В attempt3 реестр изолирован: launch и terminal сохранены, compiler rc0, отсутствие owner/child/PG принято root. Это исправляет конкретную stage collision, но не является проверкой всех lifecycle failures. Источник: [attempt2 terminal observation](../../runtime/runs/2026-10-04-rust-vrp/b-global-publication-candidate-preparation/root-build-attempt2-terminal-observation.json).

Приёмка исправленной builder attempt для обеих записей: [root attempt3 acceptance](../../runtime/runs/2026-10-04-rust-vrp/b-global-publication-candidate-preparation/root-build-attempt3-acceptance.json).


### Exact generated filepath и native evidence конечного пилота

05.10.2026 UTC. Source review выявил передачу parent directory вместо exact instance file в frozen `trust._load_case(path)` и generated validation. Контракт helper требует путь к `instance.json`, от которого определяется saved Geo travel и equipment stock; generic context его не заменяет. В frozen source-ready pilot-worker передаётся exact filepath, final и events сохраняют все21 Metrics и шесть integer cost parts, а каждый event также сохраняет actual native linkage reply с cache/identity evidence. Поздний post-reap отклоняется, shared PG absence подтверждается внешним owner после terminal replay worker. Исправления относятся к исходнику, runtime ещё не проверен. Источник: [root pilot source review](../../runtime/runs/2026-10-04-rust-vrp/b-global-publication-candidate-preparation/root-pilot-source-review.json).

### Исходная ошибка и terminal verdict отдельного stage

05.10.2026 UTC. Source review выявил setup после создания stage вне защищённой finalization и чтение terminal evidence, которое могло скрыть исходную ошибку до записи runner. В source-ready launcher setup failure и unreadable/missing terminal evidence сохраняют incomplete status и original error; registry, checkpoints и final paired output входят в stage storage accounting. Raw final metadata timestamp/counter снимается до фактического owner terminal: root custodian должен отдельно согласовать полную wall boundary и counter. Post-runner storage failure sidecar и actual tool rc отменяют pending raw complete. Source fix не доказывает runtime acceptance. Источник: [root pilot source review](../../runtime/runs/2026-10-04-rust-vrp/b-global-publication-candidate-preparation/root-pilot-source-review.json).


### Original inherited deadline и cap отдельной стадии

05.10.2026 UTC. Source-only review route-pool builder выявил риск: следующий pilot мог принять builder local deadline start+290/300 или publication cap7200/7210 за original inherited bound и остановиться по чужой phase границе. Причина: одно поле local deadline одновременно содержало original clock tightening и текущий stage cap. Что делать: сохранять inherited_work_deadline_ns/inherited_hard_deadline_ns из original ClockGuard, generated-path segment и actual UTC/MONO namespace tightening отдельно от own phase deadlines. Следующая стадия наследует только original bounds; preceding actual terminal counters+since и offline108000 по-прежнему обязательны, reset или extension нет. Исправление принято только по source; runtime open, новый commit исправления здесь не заявляется. Источник: [builder source review](../../runtime/runs/2026-10-04-rust-vrp/b-route-pool-finite-train-preparation/root-builder-source-review.json).

### Быстрый bare child, bytecode и terminal storage evidence

05.10.2026 UTC. Симптом по source review: bare native eval может завершиться до /proc observation; command intent или rc0 тогда выглядят как полноценное process evidence. Причина: bare child не имеет release handshake, actual observation возможна только после Popen, пока процесс жив. Что делать: missing observation/unknown absence записывать как unverified/incomplete или false, не как успешную cleanup проверку; не делать automatic retry. Actual builder owner/child terminal custody требуется отдельно от raw rc0 и прежних campaign terminal proofs. Bare Solve не печатает raw cache, а native eval лишь независимо пересчитывает assignment; эти evidence нельзя выдавать за raw original cached_total.

sys.dont_write_bytecode относится к текущему Python процессу и не задаёт окружение последующих Python children. Передавать PYTHONDONTWRITEBYTECODE=1 в command environment и сохранять inheritance evidence. Storage accounting должен включать растущие registry/checkpoints/top-level/terminal outputs, а raw final clocks/counter не заменяют actual owner terminal boundary. Post-runner storage failure и actual tool rc отменяют pending raw complete; missing final evidence не скрывает первоначальную ошибку. Эти условия и source corrections приняты только по исходникам, fast-child/bytecode/storage runtime acceptance остаётся открытым. Источник: [pilot source review](../../runtime/runs/2026-10-04-rust-vrp/b-route-pool-finite-train-preparation/root-pilot-source-review.json).


### Fresh capacity30 с и raw counter до actual owner terminal

05.10.2026 UTC. Симптом: GLOBAL pilot attempt1 отклонён require_launch из-за stale capacity после tool/native dispatch latency, до execute и любых child calls; pilot stage/runner отсутствуют. Причина: actual receipt был создан до review/нового tool dispatch, и30 с истекли до проверки. Что делать в отдельном явно разрешённом attempt2: создавать fresh actual host capacity и os.exec прежней pilot-command внутри одного elevated exec_command, без промежуточного dispatch. Root владеет handle/terminal receipt; unknown owner PID/failure clock не объявляются установленными. Original frozen source/grid184/budgets/criteria сохраняются, automatic retry не разрешён. Это pre-execution design, actual attempt2 результат ещё неизвестен. Источник: [attempt1 failure](../../runtime/runs/2026-10-04-rust-vrp/b-global-publication-candidate-preparation/root-pilot-launch-failure-attempt1.json).

Raw generated runner counter92289.736994592 с меньше terminal conservative106138.370488353 с, включающего whole owner/finalization. Для admission брать max conservative actual terminal ledger+since и unchanged origin charge, не raw counter как reset. Original offline108000 и UTC/MONO caps остаются прежними. Эта запись не меняет frozen sources и не заявляет runtime fix. Источник: [root campaign/B4 acceptance](../../runtime/runs/2026-10-04-rust-vrp/b-generated-path-continuation-preparation/root-campaign-and-b4-acceptance.json).


### Bare fast exit: rc0 без принятой process observation

05.10.2026 UTC. GLOBAL continuation завершила24 timed jobs, затем два Iterations256 children вернули0, но accepted_process_boundary=false; у одного actual_child_observed=false. Причина evidence failure: bare fast child мог завершиться до actual /proc observation после Popen. Requested argv/env, успешный rc и наличие output не заменяют наблюдение живого child. Сохранять incomplete и unknown absence=false, root actual terminal custody и все raw attempts; не делать automatic retry или утверждать Rust quality/determinism defect. Все160 determinism jobs остались unaccepted. Native work прежнего этапа остановлена. Последующее исполнение допускается в отдельно зарегистрированном конечном этапе исходной задачи. Источник: [GLOBAL terminal receipt](../../runtime/runs/2026-10-04-rust-vrp/b-global-publication-candidate-preparation/root-continuation-terminal.json).

### Native terminal до hard boundary не принимает whole offline cap

05.10.2026 UTC. Симптом: actual terminal upper bound96973182500867 был до retained hard97016316396620, но поздняя conservative closure observation108285.241328019 с превысила original offline108000. Причина: whole owner/review/finalization closure относится к accounting отдельно от native child terminal и raw runner sample. Не заявлять strict whole offline cap accepted по одному early terminal; сохранять actual terminal и late closure counters, не сбрасывать origin/budget и не расширять cap. Native работа уже остановлена, дальнейшие experiments относятся к отдельно зарегистрированному конечному этапу исходной задачи. Эта запись не предлагает новый runtime fix или повтор проверки. Источник полного absence coverage: [Full owned terminal receipt](../../runtime/runs/2026-10-04-rust-vrp/b-global-publication-candidate-preparation/root-continuation-all-owned-terminal.json); прежний [top-level root terminal](../../runtime/runs/2026-10-04-rust-vrp/b-global-publication-candidate-preparation/root-continuation-terminal.json); отдельная [route-pool build acceptance](../../runtime/runs/2026-10-04-rust-vrp/b-route-pool-finite-train-preparation/root-build-acceptance.json) является compiler-only, не разрешением12-job runtime pilot.


### Sampled rustc file disappears between walk and stat

05.10.2026 UTC. Симптом: монитор build accounting получил `FileNotFoundError`, когда временный rustc файл исчез после directory walk и до `stat`; compiler попытка завершилась rc1 и сохранена как неудачная. Причина: параллельная очистка временных файлов во время сборки. Узкая обработка сохраняет ранее учтённый размер консервативно; после неё одна явно разрешённая baseline попытка завершилась успешно. Источник: finite-phase build receipts.

### Порядок истории зависит от wall-time merge

05.10.2026 UTC. В 160 fixed-iteration calls все 8 cells по 20 повторов совпали по финальному assignment и шести cost parts, но 17 paired history sequences разошлись. Причина - слияние островов по wall-time порядку, который может меняться даже при одинаковом финальном плане. Не выдавать дополнительное history equality за прошедшее и не переносить этот критерий на A5, где проверяется одинаковый итоговый план. Источник: [finite observations](../../runtime/runs/2026-10-05-rust-vrp/finite-owner-ready-verification/root-finite-observations.json).


### Route-pool observation cost is not evidence of packing improvement

05.10.2026 UTC. Во всех шести prototype runs `global.improvements=0`, `island.recombine_calls=0` и `island.improvements=0`; route-pool слой не принял ни одного improvement. Малую разницу итогового плана нельзя приписывать packing promotion. На `yugocentr` p1 collection занял до 4.7846 с из 20 с; повторные route recalculation и duplicate scans являются измеряемым overhead. Bounded directed ejection-chain generation остаётся непроверенной гипотезой, не реализацией. Не встраивать старый YC041 exchange: новый результат содержит YC041 и YC004, но не YC043. Источник: finite observations и root source-grounded diagnosis.


### Команда Python в host shell

05.10.2026 UTC. Подготовка документа получила rc127 при вызове bare `python`: эта команда отсутствует в host shell WSL. До ошибки файлы не были записаны. Для служебных операций используйте `python3`, для Python пути проекта - явный `.venv/bin/python`; наличие активного окружения не предполагайте.


### Резерв времени на финализацию фазы

05.10.2026 UTC. Новая запись на русском согласно языковым правилам проекта. Операционная часть пилота ejection chain завершилась, но подготовка исходников, сборка, запуск, root review, документация, локальный commit и финализация заняли 3618.543394455 с при общем cap 3600 с. Превышение на 18.543394455 с означает, что вся фаза не принята. Предварительная оценка root оставшегося времени до запуска не учла задержки модели, инструментов и документации в последние 28 с. Для будущих фаз закладывайте фиксированный резерв 300 с на финализацию внутри исходного cap. Это рекомендация, а не проверенное исправление. Не сбрасывайте и не продлевайте закрытую фазу. Источник: [phase finalization](../../runtime/runs/2026-10-05-rust-vrp/ejection-chain-train-pilot/root-phase-finalization.json).


### Проверяйте process group перед `setsid`

Новая запись на русском согласно языковым правилам проекта. 05.10.2026 UTC. Первый pre-exec launch завершился `EPERM` на `os.setsid`, потому что запускающий tool уже был лидером process group; controller и компилятор не запускались. После ручной проверки process group запуск исправили и выполнили одну сборку. Перед `setsid` проверьте собственную группу: если `pgid == pid`, не вызывайте `setsid`; иначе вызов допустим. Не делать автоматический retry и не сбрасывать budget.


### Проверка нового бинарника при переиспользовании baseline driver

05.10.2026 UTC. Запись по-русски согласно языковому решению проекта. P6 driver использовал только принятый baseline; его `phase.verify` проверяет исходники и baseline bytes, но не новый candidate artifact. При переносе в first-wide trace phase root обнаружил отсутствующий вызов `controller.verify_artifacts(auth)` до первого запуска. Предыдущие driver и receipt сохранены как raw; после материального изменения выполнена одна финальная AST-проверка исправленного driver. Полный счётчик driver AST равен 2, builder равен 1; часы не сброшены. Для фазы с новой сборкой включайте проверку принятой compiler receipt и candidate bytes после owner gate и до чтения данных, до финальной проверки syntax. Источник: `runtime/runs/2026-10-05-rust-vrp/first-wide-fixed-trace-diagnostic/harness-preparation-receipt.json`.


### `ls` зависает в `runtime/runs`

05.10.2026. Симптом: `ls` в каталоге прогонов не возвращается дольше двух минут. Причина: в оболочке `ls` это псевдоним `eza`, который обходит 13 ГБ сырых данных. Что делать: вызывать `/bin/ls -U` и `find -maxdepth`, большие JSON читать скриптом по нужным полям.

### Контейнеры через `wslc` вместо Docker Desktop

05.10.2026, WSL 3.0.1.0. Команда `docker` из WSL не отвечает: Docker Desktop не запущен. Работает `"/mnt/c/Program Files/WSL/wslc.exe"`: `build`, `run -d -p`, `logs`, `stop`, `remove` с привычными флагами, сборка поддерживает `RUN --mount` и многоэтапный Dockerfile. Вывод в UTF-16 с `\r`, пропускать через `tr -d '\r\000'`. Опубликованный порт виден из WSL и из Windows на `127.0.0.1`. Проверено сборкой текущего Dockerfile (27 с, 451 МБ) и расчётом demo внутри контейнера: 59 заявок, 11 инженеров, 168.13 км, OR-Tools, 5 с, haversine. Тестовый образ `lct-task3-planner:wslc-test` оставлен как кэш слоёв.

### zsh не делит переменную на слова

05.10.2026. Симптом: цикл `for spec in ...; do set -- $spec; ...` получает одну склеенную строку вместо трёх аргументов. Причина: zsh, в отличие от bash, не разбивает значение переменной по пробелам. Что делать: писать `set -- $(echo $spec)` или выносить цикл в скрипт на Python.

### Значения по умолчанию в двух местах

05.10.2026. Симптом: прогоны «с настройками по умолчанию» шли с расписанием температуры 2 до 0.3, а в `Settings::default()` стояло 1 и 1. Причина: у флагов командной строки были свои значения по умолчанию. Что делать: флаги поиска необязательные, единственный источник значений `Settings::default()`. Исправлено в commit `4266e35`.

### Проверка на удаление срабатывает на `bash -c` и `sh -c`

05.10.2026. Симптом: команда с `bash -c '...'` или `run --rm image sh -c '...'` отклоняется встроенной проверкой как возможное удаление, хотя `rm` в ней нет. Что делать: не обходить проверку, а убрать вложенную оболочку: цикл вынести в скрипт на Python, контейнеру передавать команду без `sh -c`, вместо `--rm` дать контейнеру имя и убрать его командой `wslc remove имя`.

### Гейты по времени и параллельные прогоны

05.10.2026. Симптом: гейт на 1 с показал 18 из 20 на yugocentr/E, тот же бинарник на равном числе итераций даёт 20 из 20. Причина: одновременно шёл перебор настроек на других ядрах, скорость итераций упала. Что делать: итоговые гейты по времени запускать, когда больше ничего своего не считается; настройки сравнивать по итерациям (`sweep.py --as-seconds`).

### Пересборка бинарника во время тестов сервиса

05.10.2026. Тесты сервиса через Rust берут `research/vrp-rs/target/release/vrp`. Если в это время выполнить `cargo build --release`, тест, попавший на момент замены файла, уйдёт в OR-Tools и исказит счётчик уходов. Что делать: для долгих прогонов копировать бинарник в каталог прогона и указывать его через `PLANNER_VRP_BIN`.

### `trust.py bad-input` и отрицательные значения флагов

05.10.2026. Симптом: `--heat -1` даёт многострочную ошибку clap «unexpected argument», и случай не проходит по правилу одной строки. Причина: clap считает `-1` новым флагом. Что делать: передавать значение одним словом, `--heat=-1`; проверка это умеет.

### Привязка к ядрам: соседние номера это один физический процессор

05.10.2026. На этом хосте логические процессоры 0 и 1, 2 и 3 и так далее делят одно физическое ядро (`/sys/devices/system/cpu/cpu0/topology/thread_siblings_list`). Прогоны `sisr-v11-*-p4` шли с `--pin 0-3,4-7`, то есть четыре потока на двух физических ядрах, и их скорости занижены. Что делать: однопоточные прогоны привязывать к `0;2;4;6`, четырёхпоточные к `0,2,4,6;8,10,12,14`; в `gate.py --pin` наборы ядер разделяются точкой с запятой.

### Проверка инструмента на отложенных данных

05.10.2026. Симптом: пробный запуск нового `heldout_generated.py` с `--limit 8` посчитал восемь отложенных задач до заморозки ядра. Причина: у инструмента по умолчанию стоял отложенный набор. Что делать: новые инструменты проверять с `--split train`; отложенный набор запускать один раз из `acceptance.py`. Случай раскрыт в журнале, запись E24.

### Путь OR-Tools и обед при перепланировании

05.10.2026. Симптом: `solver.solve()` через OR-Tools на yugo-vostok при перепланировании в 12:30 с `lunch=True` возвращает план, который валидатор отклоняет («не удалось разместить обед с 13:00 до 15:00»), на бюджетах 1 и 8 с, с переносом и без; `solver.plan()` на таком плане завершается исключением. На demo, vostok и yugocentr нарушения нет. Это свойство существующего пути OR-Tools в этой ветке, в работе над Rust оно не исправлялось. Что делать: в сравнениях число заявок OR-Tools учитывать только для допустимых планов; воспроизведение лежит в журнале, запись E25.

### Сверка стоимости по временам валидатора

05.10.2026. Симптом: план допустим, а стоимость в отчёте решателя на 75 000 меньше, чем получается по временам валидатора. Причина: валидатор сам выбирает место обеда (самый ранний конец маршрута), решатель выбирал по стоимости. Что делать: любое правило, по которому валидатор что-то выбирает сам, повторять в решателе буквально; сверка `rust_solver.validator_cost` теперь выполняется для каждого плана и пишет предупреждение при расхождении.

### Долгий прогон и перезапуск сессии агента

06.10.2026. Симптом: сессия Claude Code после 10 часов показала «Critical memory usage (6.9GB)» и потребовала перезапуска, а фоновая задача сессии с гейтами B была её дочерним процессом. Причина роста памяти не в проекте: шесть процессов записи звука `rec` остались работать после неудачных попыток голосового ввода. Что делать: прогоны дольше получаса запускать отдельно от сессии, `setsid nohup ... > журнал 2>&1 < /dev/null &`, номер процесса писать в файл рядом; `acceptance.py` ведёт журнал шагов и с `--resume` пропускает завершённые. Перед долгой работой проверить `ps --ppid <pid сессии>` на лишние `rec`. Команда `claude --version` показывает версию на диске, а не версию работающей сессии.

### Время до цели зависит от бюджета

06.10.2026. Симптом: в сравнении B5 на yugocentr/min_engineers новое ядро доходит до цели OR-Tools за 1.07 с при бюджете 5 с и за 0.38 с при бюджете 1 с, а `1acc098` за 0.09 с при любом бюджете. Причина: первая четверть бюджета идёт при высокой температуре, и на этой паре цель достигается только после неё, поэтому время до цели растёт вместе с бюджетом. Что делать: время до цели сравнивать только при одинаковом бюджете и рядом показывать итоговую стоимость; для короткого ответа задавать короткий бюджет, а не ждать раннего плана на длинном.

### Страж по числу заявок при равной сумме штрафов

06.10.2026. Симптом: на `yugo-vostok-20260929/min_engineers` гейт показывает 0 из 20 seed «не хуже OR-Tools», хотя стоимость Rust ниже на всех seed (19 623 506 против 19 665 774 у OR-Tools за 20 с). Причина: у OR-Tools 56 заявок, у Rust 54, при этом слагаемое `drop` у обоих равно 18 000 000: два набора невыполненных заявок с одной суммой штрафов по ярусам, и модель выбирает между ними по пробегу (350 км против 392 км). Это не дефект поиска, а свойство весов модели. Что делать: при срабатывании стража сначала сравнить `drop` обеих сторон (`b-heldout-targets/runs.json`, `results.jsonl`); такие случаи считаются непройденными и выносятся пользователю отдельной строкой.

### Тест про возвраты в зону при расчёте через Rust

06.10.2026. Симптом: `test_zones.py::test_no_engineer_shuttles_back_and_forth_between_zones` при `PLANNER_SOLVER=rust` то проходит, то падает («E08 возвращается в зону, которую уже покидал: [0, 2, 0]»); три прогона набора подряд прошли, четвёртый упал. Причина: на yugo-vostok план с возвратом это локальный оптимум, в нём поиск остаётся примерно в одном расчёте из десяти при весе возврата 500 000. Что делать: не считать падение следствием последней правки, пока не проверена частота на прежнем бинарнике; замер `zone-return-weight/zr_probe.py` в каталоге прогона. Входная проверка бинарника принимает веса не больше 1 000 000.

### Тест с перехватом внутренностей OR-Tools и переключатель

06.10.2026. Симптом: новый тест проходит отдельно и падает с `KeyError` в полном наборе с `PLANNER_SOLVER=rust`. Причина: тест перехватывал `solver._solve_model`, а при включённом переключателе расчёт уходил в Rust и перехват не вызывался. Что делать: тест, которому нужен путь OR-Tools, сам выставляет `PLANNER_SOLVER=ortools`; каждый новый тест прогонять в обоих режимах.


### Смена цены в `solver.py` обесценивает сохранённые цели и экземпляры

06.10.2026. Симптом: после правки `DROP_PENALTY_BY_TIER` файлы `instances/*.json`, сгенерированный набор и `targets_train.json` продолжают хранить старые штрафы; `sweep.py` считает попадания от лучших известных стоимостей старой модели, сверка стоимости с `bridge.model_cost` при этом сходится, потому что обе стороны читают один файл экземпляра. Что делать: `python/reprice.py --instances instances/*.json`, копия набора `reprice.py --dataset ... --out ...`, затем заново `targets.py` для встроенных сценариев (`--scenario-dir data/scenarios`) и для дат (`--scenario-dir` с дополнительными днями) и объединить два файла в `targets_train.json`. До готовности целей сравнивать настройки ключом `sweep.py --relative`.

### Цели OR-Tools по времени и мои прогоны на соседних ядрах

06.10.2026. `targets.py` сначала считает OR-Tools по времени на ядрах 0, 2, 4, 6, потом Rust по 300 с. Любая моя нагрузка в первой части ослабляет цели OR-Tools в мою пользу. Что делать: на время первой части (пока не появился каталог `rust` в выходном каталоге) ничего тяжёлого не запускать.

### `pkill -f` и `pgrep -f` убивают собственную оболочку

06.10.2026. Симптом: команда с `pkill -f "sweep.py --binary ..."` завершается кодом 144, остальные команды строки не выполняются. Причина: шаблон совпадает с командной строкой самой оболочки, в которой он записан. Что делать: останавливать фоновый прогон по номеру процесса из `pgrep -f ... | head`, отдельной командой `kill <номер>`.

### Широкое принятие мешает сокращению числа инженеров

06.10.2026. Симптом: с принятием планов, меняющих состав заявок, при широком допуске на весь прогон пара yugo-vostok-20260928/min_engineers даёт 0-2 попадания из 20; из плана с 73 заявками и 11 инженерами поиск за 5 с ни разу не закрывает маршрут (0 из 12), а без широкого принятия закрывает в 9 случаях из 12. Причина: текущий план постоянно уходит от лучшего на десятки километров, и улучшения, доступные только из плотного плана, не находятся. Что делать: широкое принятие держать только в фазе разведки состава, после неё возвращаться к лучшему плану и вести обычный холодный поиск.

### Сборка в фоновой команде и копия старого бинарника

06.10.2026. Симптом: два замера с разными ключами дают почти одинаковые числа, новый ключ как будто не действует. Причина: `cargo build ... | grep ...; cp target/release/vrp ...` шли одной фоновой командой, сборка упала с ошибкой компиляции, вывод никто не увидел, а `cp` скопировал бинарник предыдущей сборки. Что делать: сборку выполнять отдельной командой на переднем плане и копировать бинарник через `&&`; имя замера в журнале сверять с тем, что реально было собрано.

### Тест продукта зависит от того, какой план нашёл решатель

06.10.2026. Симптом: `test_specification.py::test_8_1_reacts_correctly_to_intraday_change` проходит с OR-Tools и с прежним ядром Rust и падает с новым ядром в 12 расчётах из 12 с `ReplanError: заявка уже выполняется или выполнена`. Причина: тест отменял первую заявку с прибытием после 13:00, а в новом плане инженер выезжает к ней в 12:48, то есть к 13:00 она заморожена. Решатель и сервис правы, хрупок выбор цели в тесте. Что делать: после любой смены ядра или цен прогонять полный набор `backend/tests` в обоих режимах; цель события в тесте брать из `replan.freeze(...).pool`, а не по времени прибытия.

### Смена цены яруса сдвигает тест сравнения с фактом

06.10.2026. Симптом: `test_control.py::test_yugo_vostok_pays_for_stricter_constraints` падает на пути OR-Tools с отношением 1.34 при пороге 1.3, хотя решатель OR-Tools не менялся. Причина: цена подключения 1 800 000 меняет состав заявок плана (62 заявки и 463 км вместо 61 и 575), а знаменатель теста это пробег факта на тех же заявках, он упал с 450 до 345 км. План лучше по тройке продукта, отношение хуже. Что делать: при смене цен мерить этот тест на копиях кода (`accept/c3-suites/overhead.py`, копии через `git archive <коммит> backend data`), порог не трогать без решения пользователя.

### Скрипт с `solver.plan` без защиты `__main__`

06.10.2026. Симптом: скрипт с вызовом `solver.plan` на верхнем уровне падает с `RuntimeError: не удалось построить варианты:` и пустым списком причин. Причина: цель `auto` считает варианты в отдельных процессах, а они заново импортируют главный модуль. Что делать: тело скрипта держать в `main()` под `if __name__ == "__main__":`.

### Перенос ветки исследования на новую базу без merge и rebase

07.10.2026. Симптом: ветка отстала от продукта на 123 коммита, слияние и rebase запрещены. Что делать: новая ветка от продуктовой, файлы исследования переносятся командой `git checkout research/rust-vrp -- research backend/planner/core/rust_solver.py backend/tests/test_rust_solver.py docs/rust-solver.md`, правки общих файлов накладываются через `git diff <база> research/rust-vrp -- <файлы> | git apply`. `git cherry-pick --ff` при непустом индексе отказывает; если продуктовая ветка ушла вперёд до первого коммита, проще создать ветку заново от нового коммита (`git switch -c`), предварительно сохранив изменённые общие файлы в стороне.

### OR-Tools не снимает много заявок ради одной дорогой

07.10.2026. Симптом: заявка с ценой больше суммы всех остальных остаётся неназначенной при любом бюджете. Причина: локальный поиск убирает заявки по одной, каждый шаг дороже предыдущего плана. Что делать: в продукте с `72c975a` поиск повторяется от плана из одних аварий; при сравнении с Rust помните, что прогон OR-Tools тогда длиннее бюджета на 2 с пробы и повторный поиск.

### Обед меняет покрытие сильнее, чем кажется

07.10.2026. Симптом: числа через API расходятся с прямым вызовом оптимизатора на десятки километров и несколько заявок. Причина: интерфейс отправляет `lunch: true`, API и `bridge.py` по умолчанию считают без обеда. Что делать: рядом с каждым числом писать, был ли обед; экземпляры гейтов B по-прежнему без обеда, обед проверяется сеткой `parity.py`.

### Сводка считает ноль там, где сырые строки в порядке

07.10.2026. Симптом: `parity.py` печатает `from_rust: 0` при 600 запусках без уходов в OR-Tools. Причина: после замены статуса на поле `engine` сводка сравнивала значение со строкой `RUST`, а поле пишется строчными буквами; строки `results.jsonl` были верны. Что делать: подозрительный ноль в сводке сверять с сырыми строками, прежде чем перезапускать расчёт. Исправлено в commit `eaa8dfe`.

### Перехват целевой функции OR-Tools при нескольких поисках

07.10.2026. `solve()` после `72c975a` может вызвать OR-Tools до трёх раз (основной поиск, поиск по одним авариям, повтор от найденного плана) и вернуть план не последнего вызова. Перехват `ObjectiveValue()` в `or_objective.py` запоминал последний вызов. Что делать: значение привязывать к плану, который вернул выбор между поисками; в строке результата есть поле `searches`. В сетке из 600 случаев повтор не сработал ни разу, оба варианта перехвата дали одни числа.

### Допуск 0.1% зависит от того, сколько заявок не поставлено

07.10.2026. Симптом: B2 упал с 10 пар до 9, хотя поиск не менялся. Причина: на данных с графиком 2/2 почти все заявки ставятся, стоимость плана это почти один пробег, и 0.1% от неё означает 150 м на demo и vostok с целью `min_distance` и 3.8 км на yugo-vostok; на прежних данных в стоимости были десятки миллионов штрафа, и тот же допуск означал от 1.2 км на yugocentr до 47 км на yugo-vostok. Что делать: рядом с долей попаданий писать, чему равен допуск в километрах.

### Правка файла вне основного рабочего каталога

07.10.2026. Симптом: инструмент правки отказывает с `File has not been read yet`, хотя для основного каталога чтение не требуется. Причина: рабочая копия `lct-task3-vrp-rs` лежит вне основного каталога сессии. Что делать: сначала прочитать файл либо править скриптом Python с `assert` на единственное вхождение; если следом уже запущен расчёт, проверить, что правка действительно применилась.

### Цикл ожидания с pgrep ждёт сам себя

07.10.2026. Симптом: команда `until ! pgrep -f "[i]dle_runs.py"; do sleep 5; done; ... idle_runs.py ...` не закончилась за 20 минут и ничего не вывела. Причина: шаблон в скобках защищает только от совпадения с самим словом в `pgrep`, а строка всей команды оболочки дальше содержит имя скрипта без скобок, поэтому `pgrep -f` находит саму оболочку. Что делать: не ставить ожидание и запуск того же скрипта в одну команду; ждать завершения фоновой задачи по уведомлению.

### zsh не делит переменную на слова

07.10.2026. Симптом: `T="10:30 12:00"; python readiness.py --times $T` передал один аргумент `10:30 12:00`, pydantic отклонил время. Причина: оболочка сессии zsh, она не разбивает значение переменной по пробелам. Что делать: писать `${=T}`, либо класть цикл в файл с `#!/bin/sh`.

### Последняя версия продукта не в той ветке, что открыта в основной копии

07.10.2026. Симптом: продуктовые правки третьего захода стояли на `feat/dispatcher-improvements`, а в `feat/dispatcher-ui` и `upstream/main` уже были 90 файлов отличий, включая модель OR-Tools, справочник инженеров и сценарии. Причина: основная копия осталась на старой ветке, свежая лежит в соседнем рабочем каталоге `wt-clean`. Что делать: перед началом работы сравнить `git for-each-ref --sort=-committerdate` и взять самую свежую ветку продукта, а не ту, что открыта в основной копии.

### Ожидание по `pgrep -f` находит ждущий скрипт, а `pkill -f` убивает собственную команду

Симптом: скрипт `wait_sweep.sh` с циклом `while pgrep -f "sweep[.]sh"` не завершился никогда; команда `pkill -f "wait_sweep.sh"; python ...` оборвалась с кодом 144, не дойдя до python.

Причина: шаблон `sweep[.]sh` совпадает с именем самого ждущего скрипта `wait_sweep.sh`. Во втором случае строка запуска оболочки содержит текст `wait_sweep.sh`, и `pkill -f` убивает её вместе с целью.

Что делать: ждать одной строкой `timeout 580 /bin/sh -c 'while pgrep -f "имя[.]sh" >/dev/null; do /bin/sleep 10; done'` и не давать ждущему скрипту имя, в которое входит имя ожидаемого. Процессы убивать по номеру.

### Запомненные позиции вставки привязаны к ценам задачи

Симптом: остров падает с `insertion slot does not match the route` сразу после того, как закончил разведку с дешёвым возвратом в зону.

Причина: очередь восстановления помнит лучшую позицию и её цену по отпечатку маршрута. Отпечаток не зависит от цен, поэтому после перехода на другую задачу с теми же маршрутами цена из памяти не совпадает с настоящей.

Что делать: при смене задачи у острова сбрасывать очередь. Исправлено в коммите с включением новых шагов по умолчанию (`Island::settle`).

### `gate.py --pin`: наборы процессоров делятся только точкой с запятой

11.10.2026. Симптом: четырёхпоточный гейт завершился за 0.2 с с кодом 0, все строки `results.jsonl` с ошибкой `threads must be between 1 and 1`. Причина: `--pin "0,2,4,6"` без точки с запятой разбирался как четыре отдельных процессора, и четыре потока получали один процессор; в E43 набор был `0,2,4,6;8,10,12,14` и ошибка не проявлялась. Нашла короткая проверка цепочки (`acceptance.py full --smoke`). Что сделано: наборы делятся только точкой с запятой, `gate.py run` завершается с ошибкой, если хотя бы один запуск без проверенного плана, `acceptance.py` возвращает ненулевой код при любом упавшем шаге. Что делать: после правки запускающих скриптов сначала прогонять `--smoke`, а в журнале шагов смотреть не только код возврата, но и длительность шага.

### Трудный случай в быстрой проверке и по времени это разные числа

11.10.2026. Симптом: в опорной точке быстрой проверки трудный случай даёт все 83 заявки в 74 запусках из 80 на 4 потоках и в 48 из 80 на одном, а запись E42 по времени даёт 24 из 32 и 8 из 32. Причина: быстрая проверка считает на равном числе итераций от эталонной скорости, снятой на одном потоке и 5 с; расписание температуры и число эпох по времени другие. Что делать: быструю проверку читать только как сравнение кандидата с опорной точкой; цели плана по трудному случаю (20 из 20 и 24 из 32) мерить по времени шагами `lunch-hard-*` полной проверки.

### Короткая проверка цепочки и отложенные данные

11.10.2026. Первый прогон `acceptance.py full --smoke` посчитал два отложенных дня (2 seed, бюджеты гейтов) и четыре отложенные порождённые задачи: в короткой проверке стояли те же отложенные данные, что в настоящей приёмке. Числа для выбора не использовались, ядро в этот момент не менялось. Исправлено: короткая проверка подставляет вместо отложенных дней настроечный день и берёт порождённые задачи из train. Случай раскрыт в журнале, запись E45.

### Сборка с ключами замера и общий каталог `target`

11.10.2026. Сборки `--features timing` и `--features lookups` делать в отдельный каталог (`--target-dir` в каталоге прогона). Иначе `target/release/vrp`, который берут тесты сервиса и `acceptance.py full`, окажется сборкой с часами.

### reinterpretcat/vrp 1.22.1 падает на обязательном перерыве

11.10.2026. Симптом: `vrp_cli.solve_pragmatic` на задачах с обедом (`"type": "required"` у перерыва) в 12 запусках из 14 при бюджете 1 с завершается паникой `ComponentRange { name: "timestamp", ... value: 9223372036854775807 }`; при 3 с тот же вызов чаще проходит. Причина внутри чужого решателя не разбиралась. С необязательным перерывом (тип по умолчанию) паники нет, но решатель пропускает обед, и `vrp eval` отклоняет план. Что делать: стенд (`python/rivals/stand.py`) записывает такой запуск как сбой решателя; в таблицах это запуск без допустимого плана. Версия на PyPI 1.22.1, свежая сборка через `cargo install vrp-cli` не проверялась.

### jsprit считает перерыв желательным, а не обязательным

11.10.2026. Симптом: планы jsprit 2.0.0 на задачах с обедом недопустимы по `vrp eval` («lunch after the last visit does not fit»), хотя сам jsprit сообщает ноль невыполненных работ. Причина: если перерыв не помещается в маршрут, jsprit молча его не ставит и в список невыполненных не заносит. Что сделано: в адаптере `python/rivals/jsprit/JspritRun.java` целевая функция добавляет 10^9 за маршрут, который кончается позже окна обеда и не содержит перерыва. Ещё одна мелочь версии 2.0: цены типа машины читаются методом `getVehicleCostParams()`, а не `getVehicleCostParameter()`.

### Чужая нагрузка 25-36 на 16 логических процессоров во время замеров по времени

11.10.2026, 15:25-16:30. Третья сессия на машине держала среднюю нагрузку 25-36 без привязки к процессорам. Замеры по времени в этот промежуток (сетка весов, сверка целей, короткая проверка стенда) занижают число итераций у всех решателей; сравнивать их с замерами на тихой машине нельзя. Что делать: рядом с каждым числом по времени писать `/proc/loadavg` до и после; опорные числа трудного случая (20 из 20 и 24 из 32) мерить только при нагрузке ниже 8.

### PyVRP отдаёт недопустимый план, когда отказ от заявки дороже 100 000

11.10.2026. Симптом: на стенде 333 плана PyVRP из 600 на порождённом семействе недопустимы по `vrp eval` (перегруз оборудования, опоздание к окну) при любом бюджете, хотя заявки необязательные и их можно не выполнять. Причина: потолок штрафа за нарушение в `PenaltyParams` по умолчанию `max_penalty=100000`, а цена отказа от заявки у нас от 500 000; поиску дешевле нарушить ограничение, чем отказаться. Что делать: передавать `SolveParams(penalty=PenaltyParams(max_penalty=...))` с потолком выше самой дорогой заявки (в `rivals/pyvrp_run.py` десятикратная цена). Общий урок: недопустимые планы чужого решателя сначала считать ошибкой адаптера.

### jsprit: конец смены ограничивает приезд, а не конец работы

11.10.2026. Симптом: все планы jsprit на днях, где смена кончается раньше окон заявок, недопустимы («finishes at 1110, shift ends 1080»). Причина: `setLatestArrival` у машины без возврата на базу проверяет время приезда на последнюю работу. Что делать: штраф в целевой функции за маршрут, у которого `route.getEnd().getArrTime()` позже конца смены (сделано в `rivals/jsprit/JspritRun.java`). На задачах с обедом за 1 с часть планов всё равно недопустима.

### reinterpretcat/vrp 1.25.0 падает на обязательном перерыве так же, как 1.22.1

11.10.2026. Последний выпуск собран из исходников (`cargo install vrp-cli --version 1.25.0 --root runtime/rivals/vrp-cli`), адаптер запускает его при переменной `VRP_CLI_BIN`. Отличия формата: `objectives` это плоский список, а не список списков; ключ `--matrix` принимает несколько файлов подряд и не повторяется; seed не задаётся. Паника та же (`ComponentRange ... timestamp ... 9223372036854775807` в `vrp-pragmatic/src/lib.rs`): при записи ответа у перерыва, не попавшего в маршрут, время бесконечно. 10 запусков из 10 на `demo` с обедом за 1 с.

### Две команды стенда не должны дописывать один `results.jsonl`

11.10.2026. `stand.py run` дописывает строки в `results.jsonl` каталога прогона. Пока в каталоге идёт один прогон, второй (другой решатель, повтор после правки адаптера) надо вести в отдельном каталоге с символическими ссылками на `instances`, `instances.json` и `dataset`, а строки сливать после завершения обоих. Перед повтором решателя его старые строки убираются из файла, иначе продолжение по ключу их пропустит.

### Полная проверка: гейты без обеда попадают на начало ночи, когда машина чаще занята

12.10.2026. Симптом: B2 первой заморозки 6 пар из 14 против 9 в E43, хотя ядро на этих задачах не менялось. Причина: гейты без обеда идут в первые три с половиной часа полной проверки, в это время чужая сессия держала нагрузку 17-25; число итераций за 5 с упало на 14-35%. Что делать: до чтения B2 смотреть поле `load_after` шагов `b-train-*` в `acceptance-full.jsonl`; сравнивать с прежним ядром по шагу `b-base-5s-p1` той же ночи и по быстрой проверке на равных итерациях, а не с числами прошлой приёмки.

### Тест остановки поиска без улучшений стоит у своей границы, когда считает Rust

12.10.2026. Симптом: `test_solver_progress.py::test_idle_search_stops_before_upper_time_limit` упал в полном прогоне без переменной окружения (7.4 с при границе 5 с) и в одном из трёх отдельных запусков (5.3 с); в двух других 4.5 и 4.8 с. Нагрузка хоста 16-23 от чужой сессии. Причина: ядро начинает отсчёт «нет улучшений» только после горячей фазы, а её самая длинная ступень на четырёх потоках занимает 0.4 бюджета (`longest_cover_share`); при пределе 8 с и `no_improve_s=1` это 3.2 + 1 с плюс запуск процесса. OR-Tools на той же задаче из одной заявки останавливается за секунду с небольшим. К правке цен обещанных заявок отношения не имеет. Что делать: при падении этого теста перезапустить его отдельно на свободной машине; границу теста не менять без решения пользователя. По сути это свойство Rust как решателя по умолчанию: пустой поиск идёт не меньше 40% бюджета.

### В этой копии не стояли зависимости интерфейса

12.10.2026. Симптом: `npm test` в `frontend/` отвечает `vitest: not found`, а `npx tsc` молча ставит посторонний пакет `tsc` и ничего не проверяет. Причина: в рабочей копии `lct-task3-vrp-rs` не было `frontend/node_modules`. Что делать: сначала `npm ci` в `frontend/`, затем `npx tsc -b --noEmit` и `npm test`.

### У `wslc run` нет привязки к процессорам

12.10.2026. Ключа `--cpuset-cpus` нет, есть только квота `--cpus N`. Контейнер с `--cpus 8` занимает не больше восьми процессоров по времени, но на каких именно, решает планировщик; обёртка решателя читает квоту из `/sys/fs/cgroup/cpu.max` и делит потоки по ней. Замеры по времени в контейнере поэтому нельзя привязать к процессорам 0, 2, 4, 6, как замеры на хосте.

### Ветка для передачи пересобирается после каждого нового коммита

12.10.2026. `transfer/rust-vrp-v2` это рабочая ветка без закрытых экземпляров в истории. Она не обновляется сама: после нового коммита в `research/rust-vrp-v2` её нужно пересобрать командами из `commit-map.md`. Номера прежних коммитов при этом не меняются: `git filter-repo` сохраняет даты и авторов, проверено двумя прогонами подряд.

### Экземпляр словаря ядра и прежний формат читаются разными путями

19.10.2026. Симптом: `vrp solve` с экземпляром ядра падал с `missing field service` и требовал `--objective`. Причина: крейт читал только формат моста Python. Теперь формат узнаётся по полю `version`: с ним идёт `vocabulary.rs` (бюджет, seed и стартовые маршруты из экземпляра, ответ в форме `Solution`), без него прежний путь с `--objective`. Что делать: новое поле словаря добавлять в структуры `vocabulary.rs` и в `FEATURES`; поле пункта, которого там нет, разбор отклоняет (`deny_unknown_fields`), а `tiers` и `rank` объявлены и пропускаются.

### Пределы цен крейта это оценка суммы, а не пределы отдельных цен

19.10.2026. Симптом: в четырёх строгих ярусах ядро не брало крейт на демо (непостановка аварии 1.2e12 при пределе 1e12). Причина: прежние пределы 1e6 и 1e12 были страховкой от переполнения, а не свойством поиска. Теперь крейт сам считает верхнюю оценку цены плана (`cost_bound` в `instance.rs`) и отклоняет экземпляр выше 2^62; в `supports` объявлен `total` 2^61, потому что разброс загрузки у крейта считается на смену плюс начальную загрузку, а у ядра на 1440 минут. Что делать: новое слагаемое цены добавлять и в `cost_bound`, иначе проверка станет нечестной.

### Закреплённый первый визит обслуживается до поиска

19.10.2026. Симптом: тест эвристики возвратов (обе стороны каждого возврата) падал на задачах с закреплением. Причина: закреплённая заявка выходит из поиска, машина стартует из её точки, а зона прежнего старта хранится в `came_from`; сторона возврата "уехал" может быть самим закреплённым визитом, вынуть его нельзя. Что делать: тест проверяет только маршруты без закрепления; цену возврата в зону старта считают `zone_returns`, `mark_zones` и `return_change` через `came_from`, без него сверка с Б6 расходится на цену возврата.

### Перерыв закреплённого маршрута выбирается по всему маршруту

20.10.2026. Симптом: при перерыве и закреплённом первом визите цена крейта расходилась с Б6, а заявка, которую Б6 принимает, оставалась непоставленной. Причина: крейт ставил перерыв после закреплённого визита, если он там помещался, а Б6 берёт место перерыва с самым ранним концом маршрута, при равенстве раньший перерыв; часто это ожидание перед закреплённым визитом. Что делать: перерыв до закреплённого визита это состояние маршрута (`lunch_at` равен `NO_LUNCH`, старт из `Vehicle::early`), его выбирает `best_lunch` вместе с местами перерыва после визита. Цена закреплённого визита одного в маршруте лежит в `pinned_cost`, а разницу, которую дают другие заявки маршрута (опоздание визита, мягкий конец), маршрут платит в `fixed_cost`. Закреплённый визит, который маршрут не может открыть (не разрешён, не успевает вместе с перерывом, не хватает вместимости, уже закреплён за другим маршрутом), оставляет маршрут пустым, как Б6 и OR-Tools; экземпляр не отклоняется.

### Нагрузка на локальной машине мешает замерам по времени

19.10.2026. Локальная машина сейчас AMD Ryzen 7 7800X3D, 16 потоков (не i5-1240P из записей выше), средняя нагрузка от других агентов около 20. Замеры по времени на ней шумные. Что делать: качество сравнивать при равном числе итераций с одним потоком (`--iters`, результат одинаков на любой машине, проверено на Clore), скорость мерить на тихом сервере и не выдавать его числа за официальные. На Clore нет `rg`.
