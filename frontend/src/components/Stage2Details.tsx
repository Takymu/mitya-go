import { useContext, useEffect, useRef, useState, useSyncExternalStore } from 'react'

import { api } from '../api'
import { DataContext, useDayView } from '../data/hooks'
import { useT } from '../i18n/I18nProvider'
import { tr } from '../i18n/i18n'
import { command, KernelError, query } from '../kernel/client'
import { useSlotContext } from '../slots/Slot'
import { hhmm, minutes } from '../time'
import type { Engineer, NearestWindow, ObjectFactors, Order, Plan, PlanResponse, Stop } from '../types'
import { EngineerReviews, type Review } from './EngineerReviews'
import { KernelRecovery } from './KernelRecovery'
import { SavedOrderFeedback } from './OrderFeedback'
import './Stage2Details.css'

export type ChangePlan = (work: () => Promise<PlanResponse>, notice?: string) => Promise<void>

type RatingTier = 'excellent' | 'good' | 'lower'

interface EngineerRating {
  score: number
  count: number
  tier: RatingTier
  reviews: Review[]
}

interface Completion {
  id: string
  engineer_name: string
  finished_at: string
}

interface CompletionState {
  completion: Completion | null
  feedback: { stars: number; comment: string } | null
}

interface KernelCompletionState {
  completion: { engineer_id: string; at_s: number } | null
  feedback: { stars: number; comment: string } | null
}

async function completionState(plan: Plan, orderId: string, engineers?: Engineer[]): Promise<CompletionState> {
  if (plan.params.travel_model !== 'kernel') {
    return api.completion(plan.id, orderId)
  }
  const data = await query<KernelCompletionState>('execution-facts.completion', { day_id: plan.scenario_id, order_id: orderId })
  const done = data.completion
  return {
    completion: done ? { id: `${plan.scenario_id}:${orderId}`, engineer_name: engineers?.find((engineer) => engineer.id === done.engineer_id)?.name ?? done.engineer_id, finished_at: hhmm(Math.floor(done.at_s / 60)) } : null,
    feedback: data.feedback,
  }
}

const START_MODES = ['existing', 'office', 'home'] as const
const WIRINGS: ObjectFactors['wiring'][] = ['ready', 'normal', 'complex']
const STARS = [1, 2, 3, 4, 5]

const atTimeOf = (now: number | null) => (now === null ? null : hhmm(now))
const commandMinute = (now: number | null) => (now === null ? null : Math.floor(now))

export const ratingScore = (score: number) => (Math.floor(score * 100 + 1e-9) / 100).toFixed(2)

function RatingLine({ score, count, tier }: { score: number; count: number; tier?: string }) {
  const t = useT()
  if (count === 0) {
    return <span>{t('ui.planning.rating.none')}</span>
  }
  if (!tier) {
    return <span>{t('ui.planning.rating.short', { score: ratingScore(score), count })}</span>
  }

  return <span>{t('ui.planning.rating.line', { score: ratingScore(score), count, tier: t(`ui.planning.rating.tier.${tier}`) })}</span>
}

export function EngineerDetails({ engineer, plan, now, onChange }: { engineer: Engineer; plan: Plan | null; now: number | null; onChange?: ChangePlan }) {
  const t = useT()
  const { kernel, props } = useSlotContext()
  const dayId = plan?.scenario_id ?? props.dayId
  const dayRating = dayId !== null && kernel.enabled('rating')
  const ratingEnabled = !plan || plan.params.travel_model !== 'kernel' || (plan.params.plugins?.includes('rating') === true && kernel.enabled('rating'))
  const [rating, setRating] = useState<EngineerRating | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    setRating(null)
    setError('')
    if (!ratingEnabled) {
      return
    }
    if (!plan && !dayRating) {
      return
    }
    let request: Promise<EngineerRating>
    if (!plan) {
      request = query<EngineerRating>('rating.engineer', { day_id: dayId, engineer_id: engineer.id })
    } else if (plan.params.travel_model === 'kernel') {
      request = query<EngineerRating>('rating.engineer', { day_id: plan.scenario_id, plan_id: plan.id, engineer_id: engineer.id })
    } else {
      request = api.rating(plan.id, engineer.id)
    }
    request
      .then((data: EngineerRating) => active && setRating(data))
      .catch((e: Error) => active && setError(e.message))
    return () => {
      active = false
    }
  }, [plan?.id, dayId, plan?.params.travel_model, engineer.id, ratingEnabled, dayRating])
  const startMode = START_MODES.find((mode) => mode === engineer.start_mode) ?? 'existing'

  return (
    <div className="stage2-details">
      {ratingEnabled && <EngineerReviews key={`${plan?.id ?? dayId}:${engineer.id}`} reviews={!plan && !dayRating ? [] : rating?.reviews ?? null} error={error}>
        <RatingLine score={rating?.score ?? engineer.rating_score ?? 0} count={rating?.count ?? engineer.rating_count ?? 0} tier={rating?.tier ?? engineer.rating_tier} />
      </EngineerReviews>}
      {plan && plan.params.travel_model !== 'kernel' ? <label className="field">
        <span className="field-label">{t('ui.planning.start.label')}</span>
        <select
          value={startMode}
          disabled={!onChange || now !== null || !!plan.event}
          onChange={(e) => {
            const mode = e.target.value
            void onChange?.(() => api.start(plan.id, engineer.id, mode, null)).catch((err: Error) => setError(err.message))
          }}
        >
          {START_MODES.map((mode) => (
            <option key={mode} value={mode}>
              {t(`ui.planning.start.${mode}`)}
            </option>
          ))}
        </select>
      </label> : <div className="field">
        <span className="field-label">{t('ui.planning.start.label')}</span>
        <span>{t(`ui.planning.start.${startMode}`)}</span>
      </div>}
      <p className="muted" tabIndex={0} data-context-kind="address" data-context-id={engineer.id} data-context-address={engineer.start.address} data-context-lat={engineer.start.lat ?? undefined} data-context-lon={engineer.start.lon ?? undefined}>{engineer.start.address}</p>
      {error && <p role="alert">{error}</p>}
    </div>
  )
}

interface OrderDetailsProps {
  order: Order
  plan: Plan
  stop?: Stop
  nearest: NearestWindow | null
  now: number | null
  busy: boolean
  reviewDisabled?: boolean
  onChange?: ChangePlan
  engineers?: Engineer[]
}

export function OrderDetails({ order, plan, stop, nearest, now, busy, reviewDisabled = false, onChange, engineers }: OrderDetailsProps) {
  const t = useT()
  const store = useContext(DataContext)
  const kernel = plan.params.travel_model === 'kernel'
  const liveDay = useDayView(kernel ? plan.scenario_id : null, null).data
  const revision = useSyncExternalStore(store.subscribeRevision, store.revision, store.revision)
  const liveTime = kernel ? now : null
  const [factors, setFactors] = useState<ObjectFactors>(order.object_factors ?? { floor: 1, elevator: true, entrances: 1, apartments: 40, wiring: 'normal', gigabit: false })
  const [result, setResult] = useState<CompletionState | null>(null)
  const [stars, setStars] = useState(5)
  const [comment, setComment] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [agreed, setAgreed] = useState(false)
  const draft = useRef(false)
  const atTime = atTimeOf(now)
  useEffect(() => {
    draft.current = false
  }, [plan.id, order.id])
  useEffect(() => {
    let active = true
    completionState(plan, order.id, engineers)
      .then((data: CompletionState) => {
        if (!active) {
          return
        }
        setResult(data)
        if (!draft.current) {
          setStars(data.feedback?.stars ?? 5)
          setComment(data.feedback?.comment ?? '')
        }
      })
      .catch((e: Error) => active && setError(e instanceof KernelError && e.reasons[0] ? tr(e.reasons[0]) : e.message))
    return () => {
      active = false
    }
  }, [plan.id, plan.scenario_id, order.id, engineers, liveTime, liveDay, revision])
  const completion = result?.completion ?? null
  const locked = completion !== null || !!stop?.locked || (now !== null && !!stop && now >= minutes(stop.start))
  const canRate = !reviewDisabled && (completion !== null || (!!stop && now !== null && now >= minutes(stop.finish)))
  const change = (work: () => Promise<PlanResponse>) => void onChange?.(work).catch((e: Error) => setError(e.message))

  const saveFeedback = async () => {
    setPending(true)
    setError('')
    try {
      let done: CompletionState
      if (completion) {
        done = { completion, feedback: result?.feedback ?? null }
      } else if (kernel) {
        await command({ name: 'execution-facts.complete', day_id: plan.scenario_id, at: commandMinute(now), args: { order_id: order.id } })
        done = await completionState(plan, order.id, engineers)
      } else {
        done = await api.complete(plan.id, order.id, hhmm(now ?? 0))
      }
      const finished = done.completion
      if (!finished) {
        return
      }
      setResult(done)
      if (kernel) {
        await command({ name: 'execution-facts.feedback', day_id: plan.scenario_id, at: commandMinute(now), args: { order_id: order.id, stars, comment } })
        setResult(await completionState(plan, order.id, engineers))
        store.invalidate()
      } else {
        const feedback = await api.feedback(finished.id, stars, comment)
        setResult({ completion: finished, feedback })
      }
      draft.current = false
      setNotice(t('ui.planning.feedback.saved', { name: finished.engineer_name }))
      if (!kernel) {
        await onChange?.(() => api.getPlan(plan.id), t('ui.planning.feedback.savedNotice'))
      }
    } catch (e) {
      setError(e instanceof KernelError && e.reasons[0] ? tr(e.reasons[0]) : (e as Error).message)
    } finally {
      setPending(false)
    }
  }

  const withdrawFeedback = async () => {
    if (!completion) {
      return
    }
    setPending(true)
    setError('')
    try {
      if (kernel) {
        await command({ name: 'execution-facts.withdraw', day_id: plan.scenario_id, args: { order_id: order.id } })
        store.invalidate()
      } else {
        await api.withdrawFeedback(completion.id)
      }
      setResult({ completion, feedback: null })
      draft.current = false
      setStars(5)
      setComment('')
      setNotice(t('ui.planning.feedback.withdrawn'))
      if (!kernel) {
        await onChange?.(() => api.getPlan(plan.id), t('ui.planning.feedback.withdrawn'))
      }
    } catch (e) {
      setError(e instanceof KernelError && e.reasons[0] ? tr(e.reasons[0]) : (e as Error).message)
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="stage2-details">
      <SavedOrderFeedback feedback={result?.feedback ?? null} />
      {!stop && !order.attributes.cancelled_at && (kernel ? (
        plan.params.plugins?.includes('recommendations') && <KernelRecovery key={`${plan.id}:${order.id}`} plan={plan} orderId={order.id} now={now} busy={busy} />
      ) : (
        <details open>
          <summary>{t('ui.planning.recovery.title')}</summary>
          <p>{nearest?.text ?? t('ui.planning.recovery.searching')}</p>
          {order.attributes.postponed_until ? (
            <p>{t('ui.planning.recovery.postponed', { date: String(order.attributes.postponed_until) })}</p>
          ) : (
            <>
              <label className="check">
                <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
                {t('ui.planning.recovery.agreed')}
              </label>
              {nearest?.available && (
                <button type="button" disabled={!agreed || busy} onClick={() => change(() => api.recovery(plan.id, order.id, 'today', atTime))}>
                  {t('ui.planning.recovery.today', { start: nearest.window_start ?? '', end: nearest.window_end ?? '' })}
                </button>
              )}
              <button type="button" disabled={!agreed || busy} onClick={() => change(() => api.recovery(plan.id, order.id, 'tomorrow', atTime))}>
                {t('ui.planning.recovery.tomorrow')}
              </button>
            </>
          )}
        </details>
      ))}
      <details>
        <summary>
          {(order.complexity_factor ?? 1) === 1
            ? t('ui.planning.complexity.plain', { duration: order.duration_min })
            : t('ui.planning.complexity.title', { factor: (order.complexity_factor ?? 1).toFixed(2), base: order.base_duration_min ?? order.duration_min, duration: order.duration_min })}
        </summary>
        {(order.duration_explanation ?? []).map((line) => (
          <p className="muted" key={line}>
            {line}
          </p>
        ))}
        <form
          onSubmit={(e) => {
            e.preventDefault()
            setError('')
            change(() => api.factors(plan.id, order.id, factors, atTime))
          }}
        >
          <fieldset disabled={locked || busy || !onChange || !order.base_tech_min}>
            <div className="stage2-grid">
              <NumberField label={t('ui.planning.complexity.floor')} max={120} value={factors.floor} onValue={(floor) => setFactors({ ...factors, floor })} />
              <NumberField label={t('ui.planning.complexity.entrances')} max={100} value={factors.entrances} onValue={(entrances) => setFactors({ ...factors, entrances })} />
              <NumberField label={t('ui.planning.complexity.apartments')} max={10000} value={factors.apartments} onValue={(apartments) => setFactors({ ...factors, apartments })} />
              <label>
                {t('ui.planning.complexity.wiring')}
                <select value={factors.wiring} onChange={(e) => setFactors({ ...factors, wiring: e.target.value as ObjectFactors['wiring'] })}>
                  {WIRINGS.map((wiring) => (
                    <option key={wiring} value={wiring}>
                      {t(`ui.planning.complexity.wiring.${wiring}`)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label className="check">
              <input type="checkbox" checked={factors.elevator ?? false} onChange={(e) => setFactors({ ...factors, elevator: e.target.checked })} />
              {t('ui.planning.complexity.elevator')}
            </label>
            <label className="check">
              <input type="checkbox" checked={factors.gigabit ?? false} onChange={(e) => setFactors({ ...factors, gigabit: e.target.checked })} />
              {t('ui.planning.complexity.gigabit')}
            </label>
            <button type="submit">{t(plan.params.variable_duration ? 'ui.planning.complexity.apply' : 'ui.planning.complexity.enable')}</button>
          </fieldset>
        </form>
      </details>
      <details>
        <summary>{t('ui.planning.feedback.title')}</summary>
        {completion ? (
          <p>{t('ui.planning.feedback.done', { name: completion.engineer_name, time: completion.finished_at })}</p>
        ) : (
          <p className="muted">{stop ? t('ui.planning.feedback.laterAt', { time: stop.finish }) : t('ui.planning.feedback.later')}</p>
        )}
        <div className="rating-stars" role="group" aria-label={t('ui.planning.feedback.stars')}>
          {STARS.map((value) => (
            <button key={value} type="button" aria-label={t('ui.planning.feedback.star', { value })} aria-pressed={stars === value} disabled={pending || !canRate} onClick={() => { draft.current = true; setStars(value) }}>
              {t('ui.planning.feedback.value', { value })}
            </button>
          ))}
        </div>
        <textarea aria-label={t('ui.planning.feedback.comment')} placeholder={t('ui.planning.feedback.comment')} value={comment} maxLength={1000} onChange={(e) => { draft.current = true; setComment(e.target.value) }} />
        <button type="button" disabled={busy || pending || !canRate} onClick={() => void saveFeedback()}>
          {t(result?.feedback ? 'ui.planning.feedback.update' : 'ui.planning.feedback.save')}
        </button>
        {result?.feedback && (
          <button type="button" className="danger" disabled={busy || pending || reviewDisabled} onClick={() => void withdrawFeedback()}>
            {t('ui.planning.feedback.withdraw')}
          </button>
        )}
      </details>
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
    </div>
  )
}

function NumberField({ label, max, value, onValue }: { label: string; max: number; value: number | null | undefined; onValue: (value: number) => void }) {
  return (
    <label>
      {label}
      <input aria-label={label} type="number" min={1} max={max} value={value ?? ''} onChange={(e) => onValue(Number(e.target.value))} />
    </label>
  )
}
