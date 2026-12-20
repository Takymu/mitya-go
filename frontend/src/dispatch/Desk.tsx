import { useCallback, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  CalendarDays,
  ChartGantt,
  ChartNoAxesColumn,
  CheckCheck,
  CircleCheck,
  CircleAlert,
  Inbox,
  Map,
  Plus,
  RefreshCw,
  RotateCcw,
  Send as Plane,
  Upload,
  UsersRound,
} from 'lucide-react'
import '@fontsource/ibm-plex-sans/400.css'
import '@fontsource/ibm-plex-sans/500.css'
import '@fontsource/ibm-plex-sans/600.css'
import '@fontsource/ibm-plex-sans/700.css'
import { type Shift, type Worker, type Send, date, read, sorted } from './data'
import { Forms } from './Forms'
import { Queue } from './Queue'
import { Schedule } from './Schedule'
import { Field, People, Report } from './Views'
import './desk.css'

const tabs = [
  ['Смена', Map],
  ['Расписание', ChartGantt],
  ['Мастера', UsersRound],
  ['Бот мастера', Plane],
  ['Отчёт', ChartNoAxesColumn],
] as const

function Desk() {
  const [s, setShift] = useState<Shift>()
  const [tab, go] = useState(0)
  const [key, choose] = useState('')
  const [member, change] = useState('')
  const [worker, edit] = useState<Worker>()
  const [mode, open] = useState('')
  const [busy, wait] = useState(false)
  const [previewing, setPreviewing] = useState(false)
  const [toast, notify] = useState({ text: '', error: false })
  const lock = useRef(false)
  const inform = useCallback((text: string, error = false) => notify({ text, error }), [])
  const refresh = useCallback(async () => {
    try {
      const latest = await read<Shift>()
      setShift((prev) => (prev && prev.revision > latest.revision ? prev : latest))
    } catch {
      inform('Нет связи с сервером', true)
    }
  }, [inform])
  useEffect(() => {
    void refresh()
    const timer = setInterval(() => {
      if (!lock.current && !document.hidden) void refresh()
    }, 12000)
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape') open('')
    }
    document.addEventListener('keydown', escape)
    return () => {
      clearInterval(timer)
      document.removeEventListener('keydown', escape)
    }
  }, [refresh])
  useEffect(() => {
    if (!toast.text) return
    const t = setTimeout(() => inform(''), toast.error ? 5500 : 2600)
    return () => clearTimeout(t)
  }, [toast, inform])
  if (!s)
    return (
      <div className="loading">
        {toast.text || 'Загружаем смену…'}
        <button className="link" onClick={refresh}>
          Обновить
        </button>
      </div>
    )
  const job = s.jobs.find((j) => j.id === key) ?? sorted(s)[0]
  const apply = async (
    action: string,
    init: RequestInit,
    message: string,
    payload?: Record<string, unknown>,
  ) => {
    if (lock.current) return false
    lock.current = true
    wait(true)
    try {
      const next = await read<Shift>(action === 'import' ? '/import' : '', init)
      setShift(next)
      if (action === 'new' || action === 'import' || action === 'demo') {
        choose(action === 'new' ? next.jobs.at(-1)!.id : '')
        go(0)
        change('')
      }
      if (action === 'absence') {
        const affected = s.jobs.filter(
          (j) => (j.owner || j.proposed) === payload?.worker && ['assigned', 'open'].includes(j.status),
        )
        const first = next.jobs.find((j) => affected.some((a) => a.id === j.id) && j.status === 'open')
        if (first) {
          choose(first.id)
          go(0)
        }
      }
      inform(message)
      return true
    } catch (e) {
      inform((e as Error).message, true)
      await refresh()
      return false
    } finally {
      wait(false)
      lock.current = false
    }
  }
  const send: Send = (action, payload = {}, message = 'Смена обновлена') =>
    apply(
      action,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ revision: s.revision, action, ...payload }),
      },
      message,
      payload,
    )
  const load = (f: FormData) => {
    f.set('revision', String(s.revision))
    return apply('import', { method: 'POST', body: f }, 'Таблицы загружены · рассчитайте план')
  }
  const pending = s.jobs.filter((j) => j.proposed).length
  return (
    <>
      <header>
        <div className="brand">
          <img src="/mark.svg" alt="" />
          Митя<em>Go</em>
        </div>
        <nav>
          {tabs.map(([title, I], i) => (
            <button key={title} className={tab === i ? 'active' : ''} onClick={() => go(i)}>
              <I />
              {title}
            </button>
          ))}
        </nav>
        <div className="right mode">
          <i />
          {s.demo ? 'Демо · 09:00' : 'Рабочая смена'}
        </div>
        <button
          className="restart"
          title="Открыть новую демосмену"
          aria-label="Открыть новую демосмену"
          onClick={() => {
            if (window.confirm('Загрузить исходный пример? Текущая смена сохранится в локальной базе.'))
              void send('demo', {}, 'Открыта новая демосмена')
          }}
        >
          <RotateCcw />
        </button>
      </header>
      <div className="toolbar">
        <h1>{['План смены', 'Расписание', 'Мастера', 'Бот мастера', 'Отчёт за смену'][tab]}</h1>
        <span className="date">
          <CalendarDays />
          {date(s.day)}
        </span>
        {tab <= 1 && (
          <div className="actions right">
            <button className="outline" disabled={previewing} onClick={() => open('import')}>
              <Upload />
              Импорт
            </button>
            <button className="outline" disabled={previewing} onClick={() => open('new')}>
              <Plus />
              Новая заявка
            </button>
            <button
              className={pending ? 'outline' : 'primary'}
              disabled={busy || previewing}
              onClick={() => send('plan', {}, 'План рассчитан · проверьте предложения')}
            >
              <RefreshCw />
              {pending ? 'Пересчитать' : 'Рассчитать план'}
            </button>
            {!!pending && (
              <button
                className="primary"
                disabled={busy || s.invalid || previewing}
                onClick={() => send('confirm', {}, 'Назначения подтверждены')}
              >
                <CheckCheck />
                Подтвердить план · {pending}
              </button>
            )}
          </div>
        )}
        {tab === 4 && (
          <span className="right muted">
            <Inbox />
            {s.demo ? 'Синтетические данные · ' : ''}Расчёт без учёта пробок
          </span>
        )}
      </div>
      {tab === 0 && (
        <Queue
          key={s.log.at(-1)?.at}
          s={s}
          job={job}
          send={send}
          choose={choose}
          busy={busy}
          field={() => {
            change(job.owner)
            go(3)
          }}
        />
      )}
      {tab === 1 && (
        <Schedule
          onPreview={setPreviewing}
          s={s}
          job={job}
          choose={choose}
          send={send}
          busy={busy}
          field={() => {
            change(job.owner)
            go(3)
          }}
        />
      )}
      {tab === 2 && (
        <People
          s={s}
          send={send}
          edit={(w) => {
            edit(w)
            open('worker')
          }}
        />
      )}
      {tab === 3 && (
        <Field
          s={s}
          send={send}
          selected={member || job.owner || s.jobs.find((j) => j.owner)?.owner || ''}
          change={change}
        />
      )}
      {tab === 4 && <Report s={s} />}
      {mode && (
        <Forms s={s} mode={mode} worker={worker} close={() => open('')} send={send} busy={busy} load={load} />
      )}
      {toast.text && (
        <div className={'toast ' + (toast.error ? 'error' : '')} role="status">
          {toast.error ? <CircleAlert /> : <CircleCheck />}
          {toast.text}
        </div>
      )}
    </>
  )
}
createRoot(document.getElementById('root')!).render(<Desk />)
