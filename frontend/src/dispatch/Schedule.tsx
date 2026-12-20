import { useEffect, useRef, useState, type CSSProperties, type DragEvent } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  Clock3,
  GripVertical,
  LockKeyhole,
  MapPin,
  Maximize2,
  Minimize2,
  MoveVertical,
  Undo2,
  X,
} from 'lucide-react'
import { CityMap } from './Map'
import {
  clock,
  modes,
  name,
  read,
  status,
  type Shift,
  type Send,
  type Job,
  type Choices,
  type DailySchedule,
  type TransferPreview,
  type VisitSlot,
} from './data'
import './schedule.css'

type Props = {
  s: Shift
  job: Job
  choose: (key: string) => void
  send: Send
  busy: boolean
  field: () => void
  onPreview: (value: boolean) => void
}
type Carry = { key: string; revision: number; over: string; phase: 'drag' | 'pick' | 'review' }
const colors = ['#067864', '#416cad', '#9d5080', '#7654ac', '#9d6723', '#06758e', '#537a37', '#b24c31']
const minutes = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5))
const range = (start: number, end: number) => clock(start) + '–' + clock(end)
const owner = (j: Job) => j.owner || j.proposed || ''
const canMove = (j: Job) => Boolean(owner(j)) && (j.status === 'assigned' || j.status === 'open')
const hours = (start: number, end: number) =>
  Array.from({ length: Math.round((end - start) / 60) + 1 }, (_, i) => start + 60 * i)
const signed = (n: number) => (n > 0 ? '+' + n : String(n).replace('-', '−'))
const slotOf = (plan: DailySchedule, w: string, key: string) =>
  plan[w]?.slots.find((slot) => slot.job === key)

function diff(plan: DailySchedule, after: DailySchedule, source: string, dest: string, key: string) {
  const workers = [source, dest]
  const shifted = workers.flatMap((w) =>
    after[w].slots.flatMap((visit) => {
      const old = slotOf(plan, w, visit.job)
      return visit.job !== key && old && old.start !== visit.start
        ? [{ job: visit.job, from: old.start, to: visit.start }]
        : []
    }),
  )
  const travel = workers.reduce((n, w) => n + after[w].travel - plan[w].travel, 0)
  return { shifted, travel }
}

export function Schedule({ s, job, choose, send, busy, field, onPreview }: Props) {
  const [carry, carryTo] = useState<Carry | null>(null)
  const [choices, setChoices] = useState<(Choices & { key: string }) | null>(null)
  const [proposal, setProposal] = useState<{ key: string; result?: TransferPreview; error?: string }>()
  const [reason, write] = useState('')
  const [notice, warn] = useState('')
  const [large, expand] = useState(false)
  const [scale, zoom] = useState(1)
  const [workerId, inspect] = useState('')
  const scroll = useRef<HTMLDivElement>(null)
  const floating = useRef<HTMLDivElement>(null)
  const active = carry?.revision === s.revision && carry.key === job.id ? carry : null
  const origin = owner(job)
  const over = active?.over ?? ''
  const reviewing = active?.phase === 'review'
  const picking = active?.phase === 'pick'
  const moving = !!active
  useEffect(() => {
    onPreview(moving)
    return () => onPreview(false)
  }, [moving, onPreview])
  const dragging = active?.phase === 'drag'
  useEffect(() => {
    if (!dragging) return
    const follow = (e: globalThis.DragEvent) => {
      if (floating.current)
        floating.current.style.transform =
          'translate(' +
          Math.min(e.clientX + 16, window.innerWidth - 144) +
          'px,' +
          Math.max(4, e.clientY - 45) +
          'px)'
    }
    document.addEventListener('dragover', follow)
    return () => document.removeEventListener('dragover', follow)
  }, [dragging])
  const valid = choices?.key === job.id && choices.revision === s.revision ? choices : null
  function problem(id: string) {
    if (id === origin) return 'Текущий мастер'
    if (!valid) return ''
    return valid.refused[id] ?? (valid.choices.some((c) => c.worker === id) ? '' : 'Нет подходящего окна')
  }
  const rejected = over ? problem(over) : ''
  const previewKey =
    over && over !== origin && !rejected && valid
      ? new URLSearchParams({ job: job.id, worker: over, revision: String(s.revision) }).toString()
      : ''
  const preview = previewKey && proposal?.key === previewKey ? proposal.result : undefined
  const failure = previewKey && proposal?.key === previewKey ? proposal.error : ''
  const selected = preview ? over : origin
  const rows = preview?.schedule ?? s.schedule
  const selectedSlot = slotOf(rows, selected, job.id)
  const current = s.workers.find((w) => w.id === selected)
  const inspected = s.workers.find((w) => w.id === workerId)
  const changes = preview ? diff(s.schedule, preview.schedule, origin, over, job.id) : null
  const jobs = new Map(s.jobs.map((j) => [j.id, j]))
  const min = Math.floor(Math.min(...s.workers.map((w) => minutes(w.start))) / 60) * 60
  const max =
    Math.ceil(
      Math.max(
        ...s.workers.map((w) => minutes(w.end)),
        ...Object.values(rows).flatMap((r) => r.slots.map((v) => v.finish)),
      ) / 60,
    ) * 60
  const span = max - min
  const pct = (n: number) => ((n - min) * 100) / span + '%'
  const at = (a: number, b: number) => ({ left: pct(a), width: (Math.max(0, b - a) * 100) / span + '%' })
  const ticks = hours(min, max)
  const free = selected ? rows[selected]?.free : []
  const unplaced = s.jobs.filter((j) => j.status === 'open' && !j.proposed)

  useEffect(() => {
    const request = new AbortController()
    setChoices(null)
    if (canMove(job))
      read<Choices>('/options/' + encodeURIComponent(job.id), { signal: request.signal })
        .then((result) => {
          if (!request.signal.aborted) setChoices({ ...result, key: job.id })
        })
        .catch(() => {
          if (!request.signal.aborted) warn('Не удалось проверить доступность мастеров')
        })
    return () => request.abort()
  }, [s.revision, job.id, s.now])
  useEffect(() => {
    if (!previewKey) return
    const request = new AbortController()
    read<TransferPreview>('/preview?' + previewKey, { signal: request.signal })
      .then((result) => {
        if (!request.signal.aborted) setProposal({ key: previewKey, result })
      })
      .catch((e) => {
        if (!request.signal.aborted) setProposal({ key: previewKey, error: e.message })
      })
    return () => request.abort()
  }, [previewKey, s.now])
  useEffect(() => {
    if (carry && carry.revision !== s.revision) {
      carryTo(null)
      write('')
    }
  }, [s.revision, carry])
  useEffect(() => {
    const close = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        carryTo(null)
        write('')
        expand(false)
        warn('')
        inspect('')
      }
    }
    document.addEventListener('keydown', close)
    return () => document.removeEventListener('keydown', close)
  }, [])
  function cancel() {
    carryTo(null)
    write('')
    warn('')
  }
  function select(key: string) {
    cancel()
    inspect('')
    choose(key)
  }
  function begin(j: Job, phase: Carry['phase']) {
    if (!canMove(j) || busy) return
    choose(j.id)
    inspect('')
    write('')
    warn('')
    carryTo({ key: j.id, revision: s.revision, over: '', phase })
  }
  function hover(wid: string) {
    carryTo((current) =>
      current && current.phase !== 'review' && current.over !== wid ? { ...current, over: wid } : current,
    )
  }
  function drop(wid: string) {
    if (!active || busy || reviewing) return
    const issue = problem(wid)
    if (issue) {
      cancel()
      if (wid !== origin) warn(name(s, wid) + ' · ' + issue)
      return
    }
    expand(false)
    carryTo({ ...active, over: wid, phase: 'review' })
  }
  function dragOver(e: DragEvent, wid: string) {
    if (active?.phase !== 'drag') return
    e.preventDefault()
    e.dataTransfer.dropEffect = 'move'
    hover(wid)
    const panel = scroll.current!
    const box = panel.getBoundingClientRect()
    if (e.clientY < box.top + 42) panel.scrollTop -= 10
    if (e.clientY > box.bottom - 22) panel.scrollTop += 10
  }
  async function commit() {
    if (!reviewing || !preview || !reason.trim() || busy) return
    if (
      await send(
        'assign',
        { key: job.id, worker: over, reason: reason.trim() },
        '№ ' + job.id + ' · ' + name(s, over) + ' · расписание пересчитано',
      )
    )
      cancel()
  }
  const timelineRows = (wid: string) => {
    const row = rows[wid]
    // Keep the native drag source connected until drop, even while the preview
    // puts this visit in a different row. Removing it also cancels dragend.
    const source = preview && wid === origin ? slotOf(s.schedule, wid, job.id) : null
    const slots = source ? [...row.slots, source] : row.slots
    return slots.map((v) => {
      const j = jobs.get(v.job)!
      const previous = slotOf(s.schedule, wid, j.id)
      return {
        j,
        v,
        original: v === source,
        shifted: (!!previous && v.start !== previous.start) || (!!preview && job.id === j.id),
      }
    })
  }
  const summary = changes?.shifted[0]
  const paired = !!preview && !!current && !!selectedSlot
  const reasonLabel = reason.trim() ? 'Подтвердить перенос' : 'Укажите причину'
  const mapJob = preview ? { ...job, owner: over, proposed: null } : job
  const mapShift = preview ? { ...s, geometry: preview.geometry } : s
  return (
    <main className="calendar-view">
      <section className="calendar-top">
        <div className="panel map-panel calendar-map">
          <CityMap s={mapShift} job={mapJob} choose={select} preview="" initialFocus="worker" />
        </div>
        <aside className={'panel cal-inspector ' + (reviewing ? 'pending' : '')} aria-live="polite">
          {workerId && inspected && !active ? (
            <>
              <div className="spread">
                <small className="caps">Рабочий день</small>
                <button className="right icon" onClick={() => inspect('')} aria-label="К заявке">
                  <X />
                </button>
              </div>
              <h2>{inspected.name}</h2>
              <p>
                {inspected.start}–{inspected.end} · {modes[inspected.mode]} · {rows[workerId].travel} мин в
                пути
              </p>
              <b>Свободные окна</b>
              <div className="free-list">
                {rows[workerId].free.map(([a, b]) => (
                  <span key={a}>{range(a, b)}</span>
                ))}
                {!rows[workerId].free.length && (
                  <small>{inspected.absent ? 'Нет на смене' : 'Нет свободного времени'}</small>
                )}
              </div>
              <div className="cal-visits">
                {rows[workerId].slots.map((v) => (
                  <button key={v.job} onClick={() => select(v.job)}>
                    <b>№ {v.job}</b> {jobs.get(v.job)?.title}
                    <span className="right">{range(v.start, v.finish)}</span>
                  </button>
                ))}
              </div>
            </>
          ) : (
            <>
              <div className="spread">
                <small className="caps">
                  {active ? 'Перенос · ' : ''}Заявка № {job.id}
                </small>
                {job.urgent && <span className="badge red">Срочно</span>}
                {active ? (
                  <button className="right link" onClick={cancel}>
                    Отмена <X />
                  </button>
                ) : (
                  <span className="badge right">{status(job)}</span>
                )}
              </div>
              <h2>{job.title}</h2>
              <p className="cal-address">
                <MapPin />
                {job.address}
                <span>·</span>
                <Clock3 />
                {job.start}–{job.end}
              </p>
              {active ? (
                <>
                  <div className="handover">
                    <b>{name(s, origin)}</b>
                    <ArrowRight />
                    <b>{over && origin !== over ? name(s, over) : 'Выберите мастера'}</b>
                  </div>
                  {rejected || failure || notice ? (
                    <div className="cal-error" role="alert">
                      {rejected || failure || notice}
                    </div>
                  ) : paired && changes ? (
                    <div className="cal-diff">
                      <div>
                        <b>{range(selectedSlot.start, selectedSlot.finish)}</b> · в пути{' '}
                        {selectedSlot.minutes} мин ·{' '}
                        {changes.travel ? signed(changes.travel) + ' мин к плану' : 'итого без изменений'}
                      </div>
                      {summary ? (
                        <div
                          className="cal-shift"
                          title={changes.shifted
                            .map((v) => '№ ' + v.job + ' ' + clock(v.from) + ' → ' + clock(v.to))
                            .join(', ')}
                        >
                          № {summary.job} <s>{clock(summary.from)}</s> <ArrowRight />{' '}
                          <b>{clock(summary.to)}</b>
                          <span>{signed(summary.to - summary.from)} мин</span>
                          {changes.shifted.length > 1 && ' и ещё ' + (changes.shifted.length - 1)}
                        </div>
                      ) : (
                        <div>Остальные визиты сохраняют своё время</div>
                      )}
                    </div>
                  ) : (
                    <p className="cal-tip">
                      {over
                        ? 'Проверяем расписание…'
                        : 'Выберите подходящую строку. Учитываем время в пути и окна клиентов.'}
                    </p>
                  )}
                  {reviewing && paired ? (
                    <form
                      className="cal-confirm"
                      onSubmit={(e) => {
                        e.preventDefault()
                        void commit()
                      }}
                    >
                      <input
                        aria-label="Причина переноса"
                        placeholder="Причина переноса"
                        maxLength={500}
                        required
                        value={reason}
                        onChange={(e) => write(e.target.value)}
                      />
                      <button
                        className="primary"
                        type="submit"
                        disabled={busy || !reason.trim()}
                        title={reasonLabel}
                      >
                        <Check />
                        Подтвердить перенос
                      </button>
                    </form>
                  ) : null}
                </>
              ) : (
                <>
                  {current && selectedSlot ? (
                    <div className="cal-brief">
                      <b>{current.name}</b>
                      <span>
                        Выезд {clock(selectedSlot.depart)} · Работа{' '}
                        {range(selectedSlot.start, selectedSlot.finish)}
                      </span>
                    </div>
                  ) : (
                    <p>
                      {job.status === 'done'
                        ? 'Заявка выполнена'
                        : job.reason || 'Рассчитайте план, чтобы увидеть время визита'}
                    </p>
                  )}
                  {notice ? (
                    <div className="cal-error" role="alert">
                      {notice}
                    </div>
                  ) : (
                    current && (
                      <div className="cal-open">
                        <b>Свободно</b>{' '}
                        {free.length ? free.map(([a, b]) => range(a, b)).join(' · ') : 'нет окон'}
                      </div>
                    )
                  )}
                  <div className="cal-actions">
                    {canMove(job) && (
                      <button className="outline" disabled={busy} onClick={() => begin(job, 'pick')}>
                        <MoveVertical />
                        Передать
                      </button>
                    )}
                    {job.status === 'open' && job.proposed && (
                      <button
                        className="primary"
                        disabled={busy}
                        onClick={() =>
                          send('assign', { key: job.id, worker: job.proposed }, 'Назначение подтверждено')
                        }
                      >
                        <Check />
                        Назначить
                      </button>
                    )}
                    {job.owner && (
                      <button className="primary" onClick={field}>
                        К мастеру <ArrowUpRight />
                      </button>
                    )}
                  </div>
                </>
              )}
            </>
          )}
        </aside>
      </section>
      <section
        className={'panel cal-board ' + (large ? 'big ' : '') + (active?.phase === 'drag' ? 'carrying' : '')}
      >
        <div className="cal-head">
          <h2>План мастеров</h2>
          <div className="cal-key">
            <span>
              <i className="legend-job" />
              Работа
            </span>
            <span>
              <i className="legend-road" />
              Дорога
            </span>
            <span>
              <i className="legend-window" />
              Окно клиента
            </span>
            <span>
              <i className="legend-free" />
              Свободно
            </span>
          </div>
          <div className="right cal-tools">
            {s.undo && !active && (
              <button
                className="link"
                disabled={busy}
                onClick={() => {
                  choose(s.undo!)
                  void send('undo', {}, 'Прежнее расписание восстановлено')
                }}
              >
                <Undo2 />
                Отменить перенос № {s.undo}
              </button>
            )}
            <button className="link" onClick={() => zoom(scale === 1 ? 1.65 : 1)}>
              {scale === 1 ? 'Крупнее' : 'Вся смена'}
            </button>
            <button
              className="icon"
              aria-label={large ? 'Свернуть расписание' : 'Развернуть расписание'}
              onClick={() => expand(!large)}
            >
              {large ? <Minimize2 /> : <Maximize2 />}
            </button>
          </div>
        </div>
        <div className="cal-scroll" ref={scroll}>
          <div
            className="cal-grid"
            style={{ width: scale * 100 + '%', minWidth: Math.max(920, span * 1.35 + 200) }}
          >
            <div className="cal-line cal-ruler">
              <div className="cal-name">{active ? 'Перенос № ' + job.id : 'Мастер · заявок'}</div>
              <div className="cal-lane">
                {ticks.map((t, i) => (
                  <span
                    key={t}
                    style={{ left: pct(t) }}
                    className={i === 0 ? 'begin' : i === ticks.length - 1 ? 'end' : ''}
                  >
                    {clock(t)}
                  </span>
                ))}
              </div>
            </div>
            {s.workers.map((w, i) => {
              const row = rows[w.id]
              const issue = active ? problem(w.id) : ''
              const target = active && w.id === over
              const source = w.id === origin
              const options = active && valid && !issue
              const slotLabel = row.free.length ? clock(row.free[0][0]) : 'нет окон'
              const ghost = preview && source ? slotOf(s.schedule, w.id, job.id) : null
              const tint = colors[i % colors.length]
              const rowClass = [
                'cal-line cal-worker',
                source ? 'source' : '',
                options ? 'eligible' : '',
                active && issue && !source ? 'blocked' : '',
                target ? 'over' : '',
                w.absent ? 'absent' : '',
              ].join(' ')
              const eligible = valid?.choices.find((c) => c.worker === w.id)
              return (
                <div
                  key={w.id}
                  className={rowClass}
                  data-worker={w.id}
                  style={{ '--tone': tint } as CSSProperties}
                  onDragOver={(e) => dragOver(e, w.id)}
                  onDrop={(e) => {
                    e.preventDefault()
                    if (active?.phase === 'drag') drop(w.id)
                  }}
                  onMouseEnter={() => {
                    if (picking) hover(w.id)
                  }}
                  onClick={() => {
                    if (picking) drop(w.id)
                  }}
                >
                  <button
                    className="cal-name"
                    onClick={() => {
                      if (!active) {
                        const key = row.slots[0]?.job
                        if (key) choose(key)
                        inspect(w.id)
                        warn('')
                      }
                    }}
                    aria-label={picking ? 'Передать мастеру ' + w.name : 'Окна · ' + w.name}
                    title={
                      issue ||
                      w.name +
                        ' · ' +
                        w.start +
                        '–' +
                        w.end +
                        ' · ' +
                        row.free.map(([a, b]) => range(a, b)).join(', ')
                    }
                  >
                    <span className="cal-person">
                      <i />
                      {w.name}
                      <small>{row.slots.length}</small>
                    </span>
                    <small className="cal-availability">
                      {w.absent
                        ? 'Нет на смене'
                        : active && valid
                          ? issue || 'Прибытие ' + eligible?.arrival
                          : row.free.length
                            ? 'Свободно с ' + slotLabel
                            : 'Нет окон'}
                    </small>
                  </button>
                  <div
                    className="cal-lane cal-track"
                    style={{ '--step': 6000 / span + '%' } as CSSProperties}
                  >
                    <div className="cal-shift-time" style={at(minutes(w.start), minutes(w.end))} />
                    {row.free.map(([a, b]) => (
                      <span key={a} className="cal-gap" style={at(a, b)} title={'Свободно ' + range(a, b)}>
                        {(b - a) * scale >= 56 && range(a, b)}
                      </span>
                    ))}
                    {ghost && (
                      <div className="cal-ghost" style={at(ghost.start, ghost.finish)}>
                        {job.id}
                      </div>
                    )}
                    {timelineRows(w.id).map(({ j, v, shifted, original }, ix) => {
                      const isMoving = active?.key === j.id
                      const description = visitDescription(j, v)
                      return (
                        <div
                          className="cal-stop"
                          key={j.id + '-' + w.id}
                          aria-hidden={original}
                          style={original ? { visibility: 'hidden' } : undefined}
                        >
                          <i
                            className={'cal-window ' + (j.id === job.id ? 'selected' : '')}
                            style={{ ...at(minutes(j.start), minutes(j.end)), top: 3 + (ix % 2) * 4 }}
                            title={'Окно № ' + j.id + ' · ' + j.start + '–' + j.end}
                          />
                          {v.minutes > 0 && (
                            <div
                              className="cal-road"
                              style={at(v.depart, v.start)}
                              title={v.minutes + ' мин в пути · ' + range(v.depart, v.start)}
                            />
                          )}
                          <button
                            className={
                              'cal-job ' +
                              (j.id === job.id ? 'selected ' : '') +
                              (shifted ? 'rescheduled ' : '') +
                              (v.late ? 'danger ' : '') +
                              (j.urgent ? 'urgent ' : '')
                            }
                            title={description}
                            aria-label={description}
                            data-job={original ? undefined : j.id}
                            data-start={clock(v.start)}
                            style={at(v.start, v.finish)}
                            draggable={canMove(j) && !busy && !reviewing}
                            onClick={() => {
                              if (!picking && !reviewing) select(j.id)
                            }}
                            onDragStart={(e) => {
                              if (!canMove(j) || busy || reviewing) {
                                e.preventDefault()
                                return
                              }
                              e.dataTransfer.effectAllowed = 'move'
                              e.dataTransfer.setData('text/plain', j.id)
                              const blank = document.createElement('canvas')
                              blank.width = blank.height = 1
                              e.dataTransfer.setDragImage(blank, 0, 0)
                              begin(j, 'drag')
                            }}
                            onDragEnd={() => carryTo((d) => (d?.phase === 'drag' ? null : d))}
                          >
                            {!canMove(j) ? <LockKeyhole /> : v.finish - v.start >= 45 && <GripVertical />}
                            <b>{j.id}</b>
                          </button>
                          {isMoving && shifted && (
                            <span className="cal-insert" style={{ left: pct(v.finish) }}>
                              ✓
                            </span>
                          )}
                        </div>
                      )
                    })}
                    {active && issue && !source && <span className="cal-refused">{issue}</span>}
                    {s.now > min && s.now < max && <i className="cal-now" style={{ left: pct(s.now) }} />}
                  </div>
                </div>
              )
            })}
          </div>
        </div>
        <div className="cal-foot">
          {active ? (
            <b>
              {over && rejected
                ? rejected
                : reviewing
                  ? 'Проверьте изменения и подтвердите перенос'
                  : 'Подходящие мастера выделены зелёным'}
            </b>
          ) : (
            <span>Перетащите заявку в строку другого мастера или нажмите «Передать»</span>
          )}
          {unplaced.length > 0 && <small>Без мастера · {unplaced.length}</small>}
          <span className="right">В пути · {Object.values(rows).reduce((n, r) => n + r.travel, 0)} мин</span>
        </div>
      </section>
      {dragging && (
        <div className="cal-floating" ref={floating}>
          <GripVertical />№ {job.id}
        </div>
      )}
    </main>
  )
}

function visitDescription(job: Job, visit: VisitSlot) {
  return (
    '№ ' +
    job.id +
    ' · ' +
    job.title +
    ' · ' +
    job.address +
    ' · Окно ' +
    job.start +
    '–' +
    job.end +
    ' · Выезд ' +
    clock(visit.depart) +
    ' · Работа ' +
    range(visit.start, visit.finish) +
    ' · ' +
    status(job)
  )
}
