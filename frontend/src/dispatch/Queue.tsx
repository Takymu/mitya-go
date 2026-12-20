import { useEffect, useState } from 'react'
import {
  BadgeCheck,
  CarFront,
  Bike,
  Footprints,
  Check,
  ChevronRight,
  Clock3,
  MapPin,
  Search,
  Zap,
  UserRound,
  ArrowUpRight,
  CircleAlert,
} from 'lucide-react'
import {
  type Choices,
  type Send,
  type Job,
  type Shift,
  initials,
  modes,
  name,
  read,
  route,
  sorted,
  status,
} from './data'
import { CityMap } from './Map'

export function Queue({
  s,
  job,
  choose,
  send,
  field,
  busy,
}: {
  s: Shift
  job: Job
  choose: (id: string) => void
  send: Send
  field: () => void
  busy: boolean
}) {
  const [filter, setFilter] = useState('Все')
  const [query, setQuery] = useState('')
  const [answer, setAnswer] = useState<Choices>()
  const [candidate, pick] = useState('')
  const [reason, write] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    setAnswer(undefined)
    pick('')
    write('')
    setError('')
    if (job.status === 'open' && (job.proposed || s.log[0]?.action !== 'import')) {
      read<Choices>('/options/' + encodeURIComponent(job.id), { signal: controller.signal })
        .then(setAnswer)
        .catch((e) => {
          if (!controller.signal.aborted) setError(e.message)
        })
    }
    return () => controller.abort()
  }, [s.revision, job.id, job.status])
  const jobs = sorted(s).filter(
    (j) =>
      [j.title, j.address, j.id].join(' ').toLowerCase().includes(query.toLowerCase()) &&
      (filter === 'Все' ||
        (filter === 'К назначению' && j.status === 'open') ||
        (filter === 'Срочные' && j.urgent)),
  )
  const recommended = job.proposed
  const editing = candidate && candidate !== recommended
  const wid = candidate || job.owner || recommended || ''
  const person = s.workers.find((w) => w.id === wid)
  const o = answer?.choices.find((c) => c.worker === wid)
  const options = answer?.choices.filter((c) => c.worker !== wid) ?? []
  const [all, showAll] = useState(false)
  const notices = s.jobs.filter((j) => j.reminder || j.delivery === 'failed' || j.overdue)
  const submit = () =>
    send(
      'assign',
      { key: job.id, worker: wid, reason },
      'Заявка № ' + job.id + ' назначена · ' + name(s, wid),
    )
  return (
    <main className="workspace">
      <section className="queue panel">
        <div className="list-head">
          <h2>
            Заявки <span className="count">{s.jobs.length}</span>
          </h2>
          <label className="search">
            <Search size={16} />
            <input
              aria-label="Поиск заявок"
              placeholder="Номер, адрес или работа"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <div className="filters">
            {['Все', 'К назначению', 'Срочные'].map((t) => (
              <button key={t} className={t === filter ? 'on' : ''} onClick={() => setFilter(t)}>
                {t}
              </button>
            ))}
          </div>
          {notices.length > 0 && (
            <button className="alert" onClick={() => choose(notices[0].id)}>
              <CircleAlert />
              Требуют внимания · {notices.length}
            </button>
          )}
        </div>
        <div className="scroll">
          {jobs.map((j) => (
            <button
              key={j.id}
              className={'row ' + (j.id === job.id ? 'selected' : '')}
              onClick={() => choose(j.id)}
            >
              <div className="spread">
                <small>№ {j.id}</small>
                {j.urgent && (
                  <span className="badge red">
                    <Zap size={12} />
                    Срочно
                  </span>
                )}
                <span className={'right deadline ' + (j.overdue || (j.risk && j.proposed) ? 'red-text' : '')}>
                  до {j.end}
                </span>
              </div>
              <strong>{j.title}</strong>
              <span className="muted">{j.address}</span>
              <div className="tiny">
                <i className={'dot ' + j.status} />
                {status(j)}
                {(j.owner || j.proposed) && ' · ' + name(s, j.owner || j.proposed!)}
              </div>
            </button>
          ))}
          {!jobs.length && <p className="empty">Нет подходящих заявок</p>}
        </div>
      </section>
      <section className="map-panel panel">
        <CityMap s={s} job={job} choose={choose} preview={candidate} />
        <div className="numbers">
          {[
            ['К назначению', s.jobs.filter((j) => j.status === 'open').length],
            ['Назначено', s.jobs.filter((j) => j.owner).length],
            ['На смене', s.workers.filter((w) => !w.absent).length],
            ['Выполнено', s.report.finished],
          ].map(([label, v]) => (
            <div key={label}>
              <b>{v}</b>
              <small>{label}</small>
            </div>
          ))}
        </div>
      </section>
      <section className="panel detail">
        <div className="scroll info">
          <div className="spread">
            <small className="caps">Заявка № {job.id}</small>
            {job.urgent && (
              <span className="badge red">
                <Zap />
                Срочно
              </span>
            )}
            <span className="right muted">{status(job)}</span>
          </div>
          <h1>{job.title}</h1>
          <p>
            <MapPin />
            {job.address}
          </p>
          <p>
            <Clock3 />
            {job.start} – {job.end} <span className="muted">· {job.duration} мин на работу</span>
          </p>
          <p>
            <BadgeCheck />
            {job.skill}
            {job.permit && ' · ' + job.permit}
          </p>
          {job.note && <div className="note">{job.note}</div>}
          {job.reminder && <div className="alert">Мастер не ответил за 15 минут</div>}
          {job.delivery === 'failed' && <div className="alert">Сообщение в Telegram не доставлено</div>}
          {job.overdue ? (
            <div className="alert">Срок заявки истёк</div>
          ) : (
            job.risk && wid && <div className="alert">Риск опоздания · запас менее 15 минут</div>
          )}
          {error && <div className="alert">{error}</div>}
          {person && (
            <div className="proposal">
              <small className="caps">
                {job.owner ? 'Исполнитель' : editing ? 'Ваш выбор' : 'МитяGo рекомендует'}
              </small>
              <div className="person">
                <span className="avatar">{initials(person.name)}</span>
                <div>
                  <strong>{person.name}</strong>
                  <small>
                    {person.district} район · {modes[person.mode]}
                  </small>
                </div>
              </div>
              {o && (
                <>
                  <p>
                    {person.mode === 'foot' ? (
                      <Footprints />
                    ) : person.mode === 'bike' ? (
                      <Bike />
                    ) : (
                      <CarFront />
                    )}
                    ≈ {o.minutes} мин в пути · {o.km.toLocaleString('ru-RU')} км
                  </p>
                  <p>
                    <Clock3 />
                    Успеет к {o.arrival}, закончит до {o.finish}
                  </p>
                  <p>
                    <BadgeCheck />
                    {job.permit ? 'Допуск «' + job.permit + '» действует' : 'Навык подтверждён'}
                  </p>
                  {o.home && (
                    <p>
                      <MapPin />
                      Последняя заявка рядом с домом
                    </p>
                  )}
                </>
              )}
              <p>
                <UserRound />В плане {route(s, wid).length + (editing ? 1 : 0)} из {person.limit} заявок
              </p>
            </div>
          )}
          {job.owner && (
            <p className="muted">
              {job.delivery === 'local'
                ? 'Локальная карточка мастера'
                : job.delivery === 'sent'
                  ? 'Доставлено в Telegram'
                  : job.delivery === 'queued'
                    ? 'Ожидает отправки в Telegram'
                    : ''}
            </p>
          )}
          {job.status === 'deferred' && <div className="alert">{job.reason}</div>}
          {job.status === 'open' && !recommended && (
            <div className="note">
              {s.log[0]?.action === 'import'
                ? 'Рассчитайте план по загруженным таблицам'
                : answer?.choices.length
                  ? 'Обновите план смены'
                  : answer?.reason || 'Подбираем мастера…'}
            </div>
          )}
          {recommended && !editing && options.length > 0 && (
            <>
              <div className="spread more">
                <b>Другие мастера</b>
                {options.length > 2 && (
                  <button className="link" onClick={() => showAll(!all)}>
                    {all ? 'Свернуть' : 'Все варианты'}
                  </button>
                )}
              </div>
              {options.slice(0, all ? undefined : 2).map((c) => (
                <button
                  key={c.worker}
                  className="alternative"
                  onClick={() => {
                    pick(c.worker)
                    write('')
                  }}
                >
                  <b>{name(s, c.worker)}</b>
                  <span className="right">≈ {c.minutes} мин</span>
                  <ChevronRight />
                </button>
              ))}
            </>
          )}
          {editing && (
            <>
              <label className="field">
                Причина замены
                <input
                  autoFocus
                  value={reason}
                  onChange={(e) => write(e.target.value)}
                  placeholder="Например, знаком с объектом"
                  maxLength={500}
                />
              </label>
              <button className="link more" onClick={() => pick('')}>
                Вернуть рекомендацию
              </button>
            </>
          )}
        </div>
        <div className="bottom">
          {job.owner ? (
            <button className="primary full" onClick={field}>
              К мастеру <ArrowUpRight />
            </button>
          ) : job.status === 'deferred' ? (
            <button className="primary full" onClick={() => send('retry', { key: job.id })}>
              Вернуть на подбор
            </button>
          ) : recommended ? (
            <button
              disabled={busy || (!!editing && !reason.trim())}
              className="primary full"
              onClick={submit}
            >
              <Check />
              {editing ? 'Подтвердить замену' : 'Подтвердить назначение'}
            </button>
          ) : (
            <button className="primary full" onClick={() => send('plan')}>
              Рассчитать план
            </button>
          )}
        </div>
      </section>
    </main>
  )
}
