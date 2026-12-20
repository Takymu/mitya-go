import { useEffect, useState } from 'react'

import { usePlanView, usePluginQuery } from '../data/hooks'
import { useCompute, type ComputeParams } from '../data/useCompute'
import { useEdit } from '../data/useEdit'
import { useT } from '../i18n/I18nProvider'
import { useUrlState } from '../state/useUrlState'
import type { Committed, Message } from '../kernel/types'
import './Stage2Details.css'

type Source = 'manual' | 'import' | 'synthetic' | 'none'
type Wiring = 'ready' | 'normal' | 'complex'

interface Factors {
  floor: number | null
  elevator: boolean | null
  entrances: number | null
  apartments: number | null
  wiring: Wiring
  gigabit: boolean | null
}

interface HouseAnswer {
  factors: Factors | null
  source: Source
  model: string
}

const WIRINGS: Wiring[] = ['ready', 'normal', 'complex']
const EMPTY: ComputeParams = { day_id: '', args: {} }
const DEFAULT_FACTORS: Factors = { floor: 1, elevator: false, entrances: 1, apartments: 40, wiring: 'normal', gigabit: false }

export function KernelFactors({ planId, orderId }: { planId: string; orderId: string }) {
  const t = useT()
  const [{ day }] = useUrlState()
  const plan = usePlanView(planId)
  const answer = usePluginQuery<HouseAnswer>('duration-variable.factors', day === null ? null : { day_id: day, plan_id: planId, order_id: orderId })
  const edit = useEdit()
  const [factors, setFactors] = useState<Factors | null>(null)
  const [saved, setSaved] = useState(false)
  const [recompute, setRecompute] = useState<{ planId: string; version: number } | null>(null)
  const [computeParams, setComputeParams] = useState<ComputeParams>(EMPTY)
  const compute = useCompute(computeParams)

  useEffect(() => {
    if (answer.state === 'ready' && answer.data) {
      setFactors(answer.data.factors ?? DEFAULT_FACTORS)
    }
  }, [answer.state, answer.data])

  useEffect(() => {
    const current = plan.data?.plan
    if (recompute === null || !current || !plan.data) {
      return
    }
    setComputeParams({
      day_id: plan.data.day.id,
      plan_id: recompute.planId,
      expected_version: recompute.version,
      args: { plugins: current.params.plugins, settings: current.params.settings },
    })
    setRecompute(null)
  }, [recompute, plan.data])

  useEffect(() => {
    if (computeParams.plan_id) {
      void compute.start()
    }
  }, [computeParams, compute.start])

  if (plan.state !== 'ready' || !plan.data?.plan || plan.data.plan.id !== planId) {
    return null
  }
  if (answer.state !== 'ready' || !answer.data || factors === null) {
    return null
  }

  const source = answer.data.source
  const submit = async () => {
    setSaved(false)
    const committed: Committed | null = await edit.run({ name: 'duration-variable.set-factors', args: { order_id: orderId, factors } })
    if (committed?.plan_id && committed.version !== null) {
      setRecompute({ planId: committed.plan_id, version: committed.version })
      setSaved(true)
    }
  }

  return (
    <details className="stage2-details factors">
      <summary>{t('ui.planning.factors.title')}</summary>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          void submit()
        }}
      >
        <fieldset disabled={edit.state === 'sending' || compute.state === 'running'}>
          <div className="stage2-grid">
            <NumberField label={t('ui.planning.complexity.floor')} max={120} value={factors.floor} source={source} onValue={(floor) => setFactors({ ...factors, floor })} />
            <NumberField label={t('ui.planning.complexity.entrances')} max={100} value={factors.entrances} source={source} onValue={(entrances) => setFactors({ ...factors, entrances })} />
            <NumberField label={t('ui.planning.complexity.apartments')} max={10000} value={factors.apartments} source={source} onValue={(apartments) => setFactors({ ...factors, apartments })} />
            <label className="field">
              <span className="field-label">
                {t('ui.planning.complexity.wiring')} <SourceLabel source={source} />
              </span>
              <select value={factors.wiring} onChange={(event) => setFactors({ ...factors, wiring: event.target.value as Wiring })}>
                {WIRINGS.map((wiring) => (
                  <option key={wiring} value={wiring}>
                    {t(`ui.planning.complexity.wiring.${wiring}`)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="check">
            <input type="checkbox" checked={factors.elevator ?? false} onChange={(event) => setFactors({ ...factors, elevator: event.target.checked })} />
            {t('ui.planning.complexity.elevator')} <SourceLabel source={source} />
          </label>
          <label className="check">
            <input type="checkbox" checked={factors.gigabit ?? false} onChange={(event) => setFactors({ ...factors, gigabit: event.target.checked })} />
            {t('ui.planning.complexity.gigabit')} <SourceLabel source={source} />
          </label>
          <button type="submit" disabled={edit.state === 'sending' || compute.state === 'running'}>
            {t('ui.planning.factors.save')}
          </button>
        </fieldset>
      </form>
      {saved && (compute.state === 'idle' || compute.state === 'running') && <p role="status">{t('ui.planning.factors.saved')}</p>}
      {compute.state === 'running' && <p role="status">{t('ui.planning.factors.recomputing', { percent: Math.round((compute.progress ?? 0) * 100) })}</p>}
      {compute.state === 'done' && <p role="status">{t('ui.planning.factors.draftReady')}</p>}
      {compute.state === 'failed' && compute.message && <p role="alert">{t(compute.message)}</p>}
      {edit.reasons.length > 0 && <p role="alert">{edit.reasons.map((reason: Message) => t(reason)).join('; ')}</p>}
    </details>
  )
}

function SourceLabel({ source }: { source: Source }) {
  const t = useT()
  return <span className="factor-source">{t(`ui.planning.factors.source.${source}`)}</span>
}

function NumberField({ label, max, value, source, onValue }: { label: string; max: number; value: number | null; source: Source; onValue: (value: number) => void }) {
  return (
    <label className="field">
      <span className="field-label">
        {label} <SourceLabel source={source} />
      </span>
      <input aria-label={label} type="number" min={1} max={max} value={value ?? ''} onChange={(event) => onValue(Number(event.target.value))} />
    </label>
  )
}
