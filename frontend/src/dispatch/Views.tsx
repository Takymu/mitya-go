import { useState } from 'react'
import {
  BadgeCheck,
  Check,
  Clock3,
  MapPin,
  Pencil,
  Send as Plane,
  UserRoundMinus,
  UserRoundPlus,
  X,
} from 'lucide-react'
import {
  type Shift,
  type Worker,
  type Send,
  name,
  modes,
  initials,
  route,
  shortTime,
  duration,
  status,
} from './data'

export function People({ s, send, edit }: { s: Shift; send: Send; edit: (w?: Worker) => void }) {
  return (
    <main className="page">
      <div className="spread inset">
        <label className="check">
          <input type="checkbox" checked={s.home_rule} onChange={() => send('home', {}, 'План пересчитан')} />
          Последний выезд ближе к дому
        </label>
        <button className="primary right" onClick={() => edit()}>
          <UserRoundPlus />
          Добавить мастера
        </button>
      </div>
      <div className="people">
        {s.workers.map((w) => (
          <section className={'panel profile ' + (w.absent ? 'absent' : '')} key={w.id}>
            <div className="person">
              <span className="avatar">{initials(w.name)}</span>
              <div>
                <strong>{w.name}</strong>
                <small>
                  {w.district} район · {modes[w.mode]}
                </small>
              </div>
              <button className="icon right" aria-label={'Изменить ' + w.name} onClick={() => edit(w)}>
                <Pencil />
              </button>
            </div>
            <div className="spread">
              <b>{w.skills.join(' · ')}</b>
              <span className="right muted">
                {w.start} – {w.end}
              </span>
            </div>
            <div className="permits">
              {Object.entries(w.permits).map(([k, v]) => (
                <p key={k} className={v < s.day ? 'red-text' : ''}>
                  <BadgeCheck />
                  {k} до {v.split('-').reverse().join('.')}
                </p>
              ))}
            </div>
            <div className="spread">
              <span>{w.absent ? 'Нет на смене' : 'Заявок в плане'}</span>
              <b className="right">
                {route(s, w.id).length} / {w.limit}
              </b>
            </div>
            <progress value={route(s, w.id).length} max={w.limit} />
            <button
              className="outline full"
              aria-label={(w.absent ? 'Вернуть ' : 'Не вышел ') + w.name}
              onClick={() => {
                const affected = s.jobs.filter((j) => j.owner === w.id && j.status === 'assigned').length
                send(
                  'absence',
                  { worker: w.id },
                  w.absent
                    ? 'Мастер вернулся на смену'
                    : affected
                      ? 'На повторном подборе · ' + affected
                      : 'План смены обновлён',
                )
              }}
            >
              {w.absent ? (
                <>
                  <UserRoundPlus />
                  Вернуть на смену
                </>
              ) : (
                <>
                  <UserRoundMinus />
                  Не вышел
                </>
              )}
            </button>
          </section>
        ))}
      </div>
    </main>
  )
}

export function Field({
  s,
  selected,
  change,
  send,
}: {
  s: Shift
  selected: string
  change: (id: string) => void
  send: Send
}) {
  const [fail, setFail] = useState('')
  const [reason, write] = useState('')
  const person = s.workers.find((w) => w.id === selected) ?? s.workers[0]
  const jobs = s.jobs.filter((j) => j.owner === person.id)
  return (
    <main className="page field-view">
      <section className="panel roster">
        <h2>Карточки мастеров</h2>
        {s.workers.map((w) => (
          <button
            key={w.id}
            className={'person ' + (w === person ? 'highlight' : '')}
            onClick={() => change(w.id)}
          >
            <span className="avatar">{initials(w.name)}</span>
            {w.name}
            <span className="right count">{s.jobs.filter((j) => j.owner === w.id).length}</span>
          </button>
        ))}
      </section>
      <section className="phone">
        <div className="chat">
          <span className="plane">
            <Plane />
          </span>
          <div>
            <strong>МитяGo</strong>
            <small>Предпросмотр бота · {person.name}</small>
          </div>
        </div>
        <div className="messages">
          {!jobs.length && <div className="bubble">Пока нет подтверждённых заявок</div>}
          {jobs.map((j) => (
            <div key={j.id} className="bubble">
              <div className="spread">
                <small>№ {j.id}</small>
                <span className="right badge">{status(j)}</span>
              </div>
              <h2>{j.title}</h2>
              <p>
                <MapPin />
                {j.address}
              </p>
              <p>
                <Clock3 />
                {j.start} – {j.end} · {j.duration} мин
              </p>
              <p className="muted">{j.note}</p>
              {j.status === 'assigned' && (
                <button
                  className="primary full"
                  onClick={() =>
                    send('accept', { key: j.id, worker: person.id }, 'Диспетчер видит статус «Принята»')
                  }
                >
                  <Check />
                  Принял
                </button>
              )}
              {j.status === 'accepted' &&
                (fail !== j.id ? (
                  <div className="spread">
                    <button
                      className="primary"
                      onClick={() =>
                        send('done', { key: j.id, worker: person.id }, 'Заявка закрыта · отчёт обновлён')
                      }
                    >
                      <Check />
                      Выполнил
                    </button>
                    <button className="outline" onClick={() => setFail(j.id)}>
                      Не получилось
                    </button>
                  </div>
                ) : (
                  <div>
                    <label className="field">
                      Причина переноса
                      <input value={reason} onChange={(e) => write(e.target.value)} />
                    </label>
                    <div className="spread">
                      <button
                        className="primary"
                        disabled={!reason.trim()}
                        onClick={() =>
                          send('fail', { key: j.id, worker: person.id, reason }, 'Заявка перенесена')
                        }
                      >
                        Передать диспетчеру
                      </button>
                      <button className="icon" onClick={() => setFail('')}>
                        <X />
                      </button>
                    </div>
                  </div>
                ))}
            </div>
          ))}
        </div>
      </section>
      <section className="field-note">
        <small className="caps">Статусы смены</small>
        <h1>Заявки мастера</h1>
        <p>Порядок выездов мастер выбирает сам в пределах окон клиентов.</p>
        <div className="spread">
          Назначено <strong className="right">{jobs.length}</strong>
        </div>
        <div className="spread">
          Выполнено <strong className="right">{jobs.filter((j) => j.status === 'done').length}</strong>
        </div>
        <p className="muted">
          {s.demo
            ? 'Тестовый режим. Статусы сохраняются в смене, сообщения в Telegram не отправляются.'
            : 'Предпросмотр изменяет статусы текущей смены.'}
        </p>
      </section>
    </main>
  )
}

export function Report({ s }: { s: Shift }) {
  const r = s.report
  const pct = r.assignments ? Math.round((100 * r.unchanged) / r.assignments) + '%' : '—'
  return (
    <main className="page">
      <div className="report-numbers panel">
        {[
          ['Дорога по плану', shortTime(r.travel), '≈ ' + r.road_share + '% дороги и работы'],
          ['Распределение', r.assignments ? duration(r.elapsed) : '—', 'до последнего назначения'],
          ['Без правок', pct, r.unchanged + ' из ' + r.assignments + ' назначений'],
          ['Выполнено', r.finished + ' из ' + s.jobs.length, 'Просрочено · ' + r.late],
        ].map(([label, v, hint]) => (
          <section key={label}>
            <small>{label}</small>
            <b>{v}</b>
            <small>{hint}</small>
          </section>
        ))}
      </div>
      <div className="report-grid">
        <div>
          {r.historical !== null && (
            <section className="panel report-block">
              <h2>Время в пути по двум планам</h2>
              {(
                [
                  ['Из таблицы', r.historical],
                  ['МитяGo', r.travel],
                ] as const
              ).map(([label, t]) => (
                <div className="bar" key={label}>
                  <span>{label}</span>
                  <div>
                    <i style={{ width: (100 * t) / Math.max(1, r.historical!, r.travel) + '%' }} />
                  </div>
                  <b>{t} мин</b>
                </div>
              ))}
              <small>Оценка для одинакового набора заявок, без пробок</small>
            </section>
          )}
          <section className="panel report-block">
            <h2>Загрузка мастеров</h2>
            {s.workers.map((w) => (
              <div className="load" key={w.id}>
                <span>{w.name}</span>
                <progress value={route(s, w.id).length} max={w.limit} />
                <b>
                  {route(s, w.id).length} / {w.limit}
                </b>
                <small>
                  {w.absent
                    ? 'Нет на смене'
                    : '≈ ' +
                      s.jobs
                        .filter((j) => route(s, w.id).includes(j.id))
                        .reduce((n, j) => n + (j.minutes || 0), 0) +
                      ' мин в пути'}
                </small>
              </div>
            ))}
          </section>
        </div>
        <section className="panel report-block">
          <h2>Журнал смены</h2>
          {s.log.map((e, i) => (
            <div className="log" key={i}>
              <small>
                {new Date(e.at * 1000).toLocaleTimeString('ru-RU', { timeZone: 'Asia/Novosibirsk' })}
              </small>
              <div>
                <b>
                  {e.job && '№ ' + e.job + ' · '}
                  {e.text}
                </b>
                <small>
                  {name(s, e.worker)}
                  {e.reason && ' · ' + e.reason}
                  {e.source === 'telegram' && ' · Telegram'}
                </small>
              </div>
            </div>
          ))}
        </section>
      </div>
    </main>
  )
}
