import { useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore } from 'react'

import { useObjectContextMenu } from '../../shell/useObjectContextMenu'
import { DataContext, useDayView, useCompare, useKernelPlan } from '../../data/hooks'
import { queryKey, type Loaded, type QueryName } from '../../data/store'
import { useEdit } from '../../data/useEdit'
import { RecoveryDecision } from '../../day/DayPanel'
import { formatDate, formatKm, formatTime } from '../../i18n/format'
import { useT } from '../../i18n/I18nProvider'
import type { Message, PlanView } from '../../kernel/types'
import type { SlotProps } from '../../slots/types'
import {
  affectedOrders,
  interruptedOrders,
  nextDate,
  postponedOrders,
  type AffectedOrder,
  type PostponedOrder,
} from './affected'
import './recovery.css'

interface CandidateRow {
  engineer_id: string
  feasible: boolean
  position: number | null
  start: number | null
  added_m: number | null
  reason: Message | null
}

interface NearestOption {
  window: [number, number]
  engineer_id: string
  start: number
  added_m: number
}

interface NearestAnswer {
  available: boolean
  window?: [number, number]
  engineer_id?: string
  start?: number
  added_m?: number
  message?: Message
  options?: NearestOption[]
}

const OFF: Loaded<never> = { state: 'off', data: null, error: null }

export function RecoveryPanel({ dayId, planId, at }: SlotProps) {
  const t = useT()
  const context = useObjectContextMenu()
  const store = useContext(DataContext)
  const edit = useEdit(dayId === null ? undefined : { day_id: dayId, plan_id: planId })
  const plan = useKernelPlan(dayId, planId)
  const parent = useLineage(dayId, plan.data)
  const root = parent.data?.[0] ?? null
  const rootId = root?.plan?.id ?? null
  const compare = useCompare(rootId === planId ? null : rootId, planId)
  const day = useDayView(dayId, at === null ? null : at * 60)
  const date = plan.data?.day.date ?? ''
  const selectedId = day.data?.plan?.id ?? null
  const selected = useKernelPlan(selectedId !== null && selectedId !== planId ? dayId : null, selectedId)
  const postponed = useMemo(() => postponedOrders(day.data?.events ?? [], date), [day.data, date])
  const affected = useMemo(() => {
    const found = new Map(affectedOrders(compare.data, root?.unassigned.map((item) => item.order_id) ?? []).map((item) => [item.orderId, item]))
    const backlog = new Set(root?.unassigned.map((item) => item.order_id) ?? [])
    const nowAssigned = new Set(Object.values(plan.data?.plan?.routes ?? {}).flat())
    for (const ancestor of parent.data ?? []) {
      for (const orderId of Object.values(ancestor.plan?.routes ?? {}).flat()) {
        if (!backlog.has(orderId) && !nowAssigned.has(orderId) && day.data?.pool.includes(orderId)) {
          found.set(orderId, { orderId, kind: 'dropped' })
        }
      }
    }
    for (const item of interruptedOrders(day.data)) {
      found.set(item.orderId, item)
    }
    const queued = new Set(postponed.map((item) => item.orderId))
    return [...found.values()].filter((item) => !queued.has(item.orderId) && (item.kind !== 'dropped' || Boolean(day.data?.pool.includes(item.orderId))))
  }, [compare.data, parent.data, root, plan.data, day.data, postponed])
  const held = useMemo(() => new Map(Object.entries(plan.data?.plan?.routes ?? {}).flatMap(([engineer, ids]) => ids.map((id) => [id, engineer] as const))), [plan.data])
  const assigned = useMemo(() => new Set([...held.keys(), ...Object.values(selected.data?.plan?.routes ?? {}).flat()]), [held, selected.data])
  const engineers = useMemo(
    () => new Map((plan.data?.engineers ?? []).map((engineer) => [engineer.id, engineer.name])),
    [plan.data],
  )
  const orders = useMemo(
    () => new Map((plan.data?.orders ?? []).map((order) => [order.id, order])),
    [plan.data],
  )
  const failure = edit.state !== 'idle'

  const rescheduleToday = async (orderId: string, option: NearestOption) => {
    const committed = await edit.run({ name: 'recommendations.today', args: { order_id: orderId, window: option.window, agreed: true }, at })
    if (committed !== null) {
      await edit.run({ name: 'customer-confirmation.confirm', args: { order_id: orderId, at_min: option.start }, at })
    }
  }

  const reads: Array<[string, Loaded<unknown>]> = [['plan', plan], ['parent', parent], ['day', day]]
  if (rootId !== null && rootId !== planId) {
    reads.push(['comparison', compare])
  }
  if (selectedId !== null && selectedId !== planId) {
    reads.push(['selected', selected])
  }
  const unfinished = reads.filter(([, read]) => read.state !== 'ready')
  if (unfinished.length > 0) {
    return (
      <section className="rc-panel" {...context.handlers} aria-label={t('ui.recovery.title')}>
        {context.menu}
        <RecoveryDecision />
        {unfinished.map(([name, read]) => <ReadStatus key={name} name={name} read={read} retry={() => store.invalidate()} />)}
      </section>
    )
  }

  return (
    <section className="rc-panel" {...context.handlers} aria-label={t('ui.recovery.title')}>
      {context.menu}
      <RecoveryDecision />
      <header className="rc-head">
        <h3>{t('ui.recovery.title')}</h3>
        <span className="rc-count">{t('ui.recovery.count', { count: affected.length })}</span>
      </header>
      {failure && (
        <div className="rc-error" role="alert">
          {edit.reasons.map((reason, index) => (
            <p key={`${reason.key}-${index}`}>{t(reason)}</p>
          ))}
          {edit.state !== 'sending' && (
            <button type="button" className="small" onClick={edit.reload}>
              {t('ui.recovery.reload')}
            </button>
          )}
        </div>
      )}
      {affected.length === 0 && postponed.length === 0 && <p className="rc-note">{t('ui.recovery.empty')}</p>}
      {affected.length > 0 && (
        <ol className="rc-orders">
          {affected.map((order) => (
            <RecoveryOrder
              key={order.orderId}
              order={order}
              dayId={dayId}
              planId={planId}
              at={at}
              date={date}
              address={orders.get(order.orderId)?.point?.address ?? null}
              reason={plan.data?.unassigned.find((item) => item.order_id === order.orderId)?.reason ?? null}
              engineers={engineers}
              holder={held.get(order.orderId) ?? null}
              eligible={!assigned.has(order.orderId) && Boolean(day.data?.pool.includes(order.orderId))}
              busy={edit.state === 'sending'}
              onMove={(engineerId) => void edit.run({ name: 'manual-edit.move', args: { order_id: order.orderId, engineer_id: engineerId, position: 'best' }, at })}
              onToday={(option) => void rescheduleToday(order.orderId, option)}
              onTomorrow={() => void edit.run({ name: 'recommendations.tomorrow', args: { order_id: order.orderId, agreed: true }, at })}
            />
          ))}
        </ol>
      )}
      {postponed.length > 0 && <PostponedQueue rows={postponed} orders={orders} />}
    </section>
  )
}

interface RecoveryOrderProps {
  order: AffectedOrder
  dayId: string | null
  planId: string | null
  at: number | null
  date: string
  address: string | null
  reason: Message | null
  engineers: Map<string, string>
  holder: string | null
  eligible: boolean
  busy: boolean
  onMove: (engineerId: string) => void
  onToday: (option: NearestOption) => void
  onTomorrow: () => void
}

function RecoveryOrder({ order, dayId, planId, at, date, address, reason, engineers, holder, eligible, busy, onMove, onToday, onTomorrow }: RecoveryOrderProps) {
  const t = useT()
  const [expanded, setExpanded] = useState(false)

  return (
    <li className="rc-order" tabIndex={0} data-context-kind="order" data-context-id={order.orderId}>
      <div className="rc-order-head">
        <span className="rc-order-id">{order.orderId}</span>
        <span className={`rc-kind ${order.kind}`}>{t(`ui.recovery.reason.${order.kind}`)}</span>
      </div>
      {address && <p className="rc-address">{address}</p>}
      {reason && <p className="rc-reason">{t(reason)}</p>}
      <button type="button" className="small rc-expand" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        {expanded ? t('ui.recovery.hide') : t('ui.recovery.options')}
      </button>
      {expanded && (
        <RecoveryOptions
          order={order}
          dayId={dayId}
          planId={planId}
          at={at}
          date={date}
          engineers={engineers}
          holder={holder}
          eligible={eligible}
          busy={busy}
          onMove={onMove}
          onToday={onToday}
          onTomorrow={onTomorrow}
        />
      )}
    </li>
  )
}

interface RecoveryOptionsProps {
  order: AffectedOrder
  dayId: string | null
  planId: string | null
  at: number | null
  date: string
  engineers: Map<string, string>
  holder: string | null
  eligible: boolean
  busy: boolean
  onMove: (engineerId: string) => void
  onToday: (option: NearestOption) => void
  onTomorrow: () => void
}

function RecoveryOptions({ order, dayId, planId, at, date, engineers, holder, eligible, busy, onMove, onToday, onTomorrow }: RecoveryOptionsProps) {
  const t = useT()
  const candidates = usePluginQuery<CandidateRow[]>('reachability.candidates', queryArgs(dayId, planId, at, order.orderId))
  const nearest = usePluginQuery<NearestAnswer>(eligible ? 'recommendations.nearest' : null, queryArgs(dayId, planId, at, order.orderId, RECOVERY_LIMIT))
  const store = useContext(DataContext)
  const [selected, setSelected] = useState(0)
  const [agreed, setAgreed] = useState(false)
  const settled = nearest.state === 'ready' ? nearest.data : null
  const today = useMemo(() => offersOf(settled), [settled])
  const option = today[Math.min(selected, today.length - 1)] ?? null
  const engineer = candidates.state === 'ready' ? candidates.data?.find((row) => row.feasible && row.engineer_id !== holder) ?? null : null
  const canReschedule = eligible && nearest.state === 'ready' && settled?.message?.key !== 'recommendations.not-displaced'
  const tomorrow = date === '' ? '' : nextDate(date)
  const name = (id: string) => engineers.get(id) ?? id

  return (
    <>
      <section className="rc-option">
        <h4>{t('ui.recovery.engineer.title')}</h4>
        {engineer && engineer.start !== null ? (
          <div className="rc-action">
            <p className="rc-figure">
              {t('ui.recovery.engineer.row', {
                name: name(engineer.engineer_id),
                start: formatTime(engineer.start),
                km: formatKm((engineer.added_m ?? 0) / 1000, 1),
              })}
            </p>
            <button type="button" className="small" disabled={busy} onClick={() => onMove(engineer.engineer_id)}>
              {t('ui.recovery.engineer.apply')}
            </button>
          </div>
        ) : candidates.state === 'ready' ? (
          <p className="rc-muted">{t('ui.recovery.engineer.none')}</p>
        ) : <ReadStatus name="candidates" read={candidates} retry={() => void store.load('reachability.candidates' as QueryName, queryArgs(dayId, planId, at, order.orderId) as never)} />}
      </section>
      {eligible && <section className="rc-option">
        <h4>{t('ui.recovery.today.title')}</h4>
        {nearest.state === 'loading' && <p className="rc-muted">{t('ui.recovery.loading.today')}</p>}
        {nearest.state === 'ready' && today.length > 0 && (
          <div className="rc-choices" role="radiogroup" aria-label={t('ui.recovery.today.title')}>
            {today.map((row, index) => (
              <label key={`${row.window[0]}-${row.engineer_id}`} className={index === selected ? 'rc-choice on' : 'rc-choice'}>
                <input
                  type="radio"
                  name={`recovery-${order.orderId}`}
                  checked={index === selected}
                  onChange={() => setSelected(index)}
                />
                <span>
                  {t('ui.recovery.today.option', {
                    start: formatTime(row.window[0]),
                    end: formatTime(row.window[1]),
                    name: name(row.engineer_id),
                    km: formatKm((row.added_m ?? 0) / 1000, 1),
                  })}
                </span>
              </label>
            ))}
          </div>
        )}
        {nearest.state === 'ready' && today.length === 0 && (
          <p className="rc-muted">{t(settled?.message ?? 'ui.recovery.today.none')}</p>
        )}
        {nearest.state === 'error' && <ReadStatus name="today" read={nearest} retry={() => void store.load('recommendations.nearest' as QueryName, queryArgs(dayId, planId, at, order.orderId, RECOVERY_LIMIT) as never)} />}
      </section>}
      {eligible && <>
      <label className="rc-agreed">
        <input type="checkbox" checked={agreed} onChange={(event) => setAgreed(event.target.checked)} />
        {t('ui.recovery.agreed')}
      </label>
      <div className="rc-actions">
        <button type="button" className="primary small" disabled={busy || !agreed || !canReschedule || option === null} onClick={() => option && onToday(option)}>
          {t('ui.recovery.today.apply')}
        </button>
        <button type="button" className="small" disabled={busy || !agreed || !canReschedule || tomorrow === ''} onClick={onTomorrow}>
          {tomorrow === '' ? t('ui.recovery.tomorrow.none') : t('ui.recovery.tomorrow', { date: formatDate(tomorrow) })}
        </button>
      </div>
      </>}
    </>
  )
}

function PostponedQueue({ rows, orders }: { rows: PostponedOrder[]; orders: Map<string, PlanView['orders'][number]> }) {
  const t = useT()
  const date = rows[0]?.date ?? ''

  return (
    <section className="rc-queue" aria-label={t('ui.recovery.queue.title', { date: formatDate(date) })}>
      <h3>{t('ui.recovery.queue.title', { date: formatDate(date) })}</h3>
      <ul>
        {rows.map((row) => (
          <li key={row.orderId} tabIndex={0} data-context-kind="order" data-context-id={row.orderId}>
            <span className="rc-order-id">{row.orderId}</span>
            {orders.get(row.orderId)?.point?.address && <span className="rc-address">{orders.get(row.orderId)?.point?.address}</span>}
          </li>
        ))}
      </ul>
    </section>
  )
}

function ReadStatus({ name, read, retry }: { name: string; read: Loaded<unknown>; retry: () => void }) {
  const t = useT()
  const failed = read.state === 'error' || read.state === 'off'

  return <div className={failed ? 'rc-error' : 'rc-note'} role={failed ? 'alert' : 'status'}>
    <p>{t(`ui.recovery.${failed ? 'failed' : 'loading'}.${name}`)}</p>
    {failed && <button type="button" className="small" onClick={retry}>{t('ui.recovery.reload')}</button>}
  </div>
}

function useLineage(dayId: string | null, plan: PlanView | null): Loaded<PlanView[]> {
  const store = useContext(DataContext)
  const revision = useSyncExternalStore(store.subscribeRevision, store.revision, store.revision)
  const [result, setResult] = useState<{ plan: PlanView; revision: number; read: Loaded<PlanView[]> } | null>(null)
  useEffect(() => {
    if (dayId === null || plan === null) {
      return
    }
    let active = true
    const current = plan
    const day = dayId
    async function load() {
      let root = current
      const lineage = [root]
      while (root.plan?.parent_id != null) {
        const read = await store.load('kernel.plan', { day_id: day, plan_id: root.plan.parent_id })
        if (read.state !== 'ready' || read.data === null) {
          if (active) {
            setResult({ plan: current, revision, read: { state: read.state, error: read.error, data: null } })
          }
          return
        }
        root = read.data
        lineage.unshift(root)
      }
      if (active) {
        setResult({ plan: current, revision, read: { state: 'ready', data: lineage, error: null } })
      }
    }
    void load()
    return () => { active = false }
  }, [store, dayId, plan, revision])

  return result?.plan === plan && result.revision === revision ? result.read : { state: 'loading', data: null, error: null }
}

const RECOVERY_LIMIT = 3

function queryArgs(dayId: string | null, planId: string | null, at: number | null, orderId: string, limit?: number): Record<string, unknown> | null {
  if (dayId === null || planId === null) {
    return null
  }

  return { day_id: dayId, plan_id: planId, at, order_id: orderId, ...(limit === undefined ? {} : { limit }) }
}

function offersOf(answer: NearestAnswer | null): NearestOption[] {
  if (answer === null || !answer.available) {
    return []
  }
  if (answer.options !== undefined && answer.options.length > 0) {
    return answer.options
  }
  if (answer.window !== undefined && answer.engineer_id !== undefined && answer.start !== undefined) {
    return [{ window: answer.window, engineer_id: answer.engineer_id, start: answer.start, added_m: answer.added_m ?? 0 }]
  }

  return []
}

function usePluginQuery<T>(name: string | null, args: Record<string, unknown> | null): Loaded<T> {
  const store = useContext(DataContext)
  const text = args === null ? null : JSON.stringify(args)
  const stable = useMemo(() => (text === null ? null : (JSON.parse(text) as Record<string, unknown>)), [text])
  const key = name === null || stable === null ? '' : queryKey(name, stable)
  const subscribe = useCallback((listener: () => void) => (key === '' ? () => undefined : store.subscribe(key, listener)), [store, key])
  const snapshot = useCallback(
    () => (name === null || stable === null ? OFF : (store.read(name as QueryName, stable as never) as Loaded<T>)),
    [store, name, stable],
  )
  return useSyncExternalStore(subscribe, snapshot, snapshot)
}
