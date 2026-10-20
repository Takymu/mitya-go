import { ArrowLeftRight, ChevronDown } from 'lucide-react'
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'

import type { Translator } from '../i18n/i18n'
import { useEditor, type AnalysisPair } from '../shell/editor-context'
import type { Metrics, MineVariant, Plan, SavedPlan, Variant } from '../types'
import { hhmm } from '../time'
import { figureParts } from '../tree/PlanRow'
import type { TreePlan } from '../tree/project-tree'
import { BASELINE } from '../useComparedPlans'
import { useAnalysisT as useT } from './i18n'

export interface ShownPair {
  a: string
  b: string
}

export interface PlanOption {
  id: string
  title: string
  group: 'accepted' | 'considered'
  baseline: boolean
  time: string | null
  figures: string
}

export function shownPair(pair: AnalysisPair, currentId: string, proposalId: string | null, defaultA = BASELINE, defaultB = currentId): ShownPair {
  if (proposalId !== null && pair.a === null && pair.b === null) {
    return { a: currentId, b: proposalId }
  }

  return { a: pair.a ?? defaultA, b: pair.b ?? defaultB }
}

interface PlanPickerProps {
  pair: ShownPair
  options: PlanOption[]
}

export function PlanPicker({ pair, options }: PlanPickerProps) {
  const { setAnalysisPair } = useEditor()
  const t = useT()

  return (
    <div className="an-picker" role="group" aria-label={t('ui.analysis.pick.group')}>
      <PlanSelect letter={t('ui.analysis.badge.a')} roleLabel={t('ui.analysis.role.before')} label={t('ui.analysis.pick.a')} value={pair.a} other={pair.b} options={options} onChange={(a) => setAnalysisPair({ ...pair, a })} />
      <button type="button" className="an-swap" title={t('ui.analysis.pick.swap')} aria-label={t('ui.analysis.pick.swap')} onClick={() => setAnalysisPair({ a: pair.b, b: pair.a })}>
        <ArrowLeftRight aria-hidden="true" />
      </button>
      <PlanSelect letter={t('ui.analysis.badge.b')} roleLabel={t('ui.analysis.role.after')} label={t('ui.analysis.pick.b')} value={pair.b} other={pair.a} options={options} onChange={(b) => setAnalysisPair({ ...pair, b })} />
    </div>
  )
}

interface PlanSelectProps {
  letter: string
  roleLabel: string
  label: string
  value: string
  other: string
  options: PlanOption[]
  onChange: (id: string) => void
}

function PlanSelect({ letter, roleLabel, label, value, other, options, onChange }: PlanSelectProps) {
  const t = useT()
  const id = useId()
  const box = useRef<HTMLDivElement>(null)
  const search = useRef({ text: '', time: 0 })
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(value)
  const ordered = [...options].sort((a, b) => Number(a.group === 'considered') - Number(b.group === 'considered'))
  const available = ordered.filter((option) => option.id !== other)
  const title = options.find((option) => option.id === value)?.title ?? value

  useEffect(() => {
    if (!open) {
      return
    }
    const closeOutside = (event: PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [open])

  useEffect(() => {
    if (open) {
      document.getElementById(`${id}-${active}`)?.scrollIntoView?.({ block: 'nearest' })
    }
  }, [open, active, id])

  const choose = (next: string) => {
    onChange(next)
    setOpen(false)
  }
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.ctrlKey || event.metaKey) {
      return
    }
    if (event.key === 'Tab' || event.key === 'Escape') {
      setOpen(false)
      if (open && event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
      }
      return
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (open) {
        choose(active)
      } else {
        setActive(value)
        setOpen(true)
      }
      return
    }
    const index = available.findIndex((option) => option.id === (open ? active : value))
    let next: PlanOption | undefined
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      const step = event.key === 'ArrowDown' ? 1 : -1
      next = available[(index + step + available.length) % available.length]
    } else if (event.key === 'Home' || event.key === 'End') {
      next = available[event.key === 'Home' ? 0 : available.length - 1]
    } else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
      const time = performance.now()
      search.current = { text: time - search.current.time < 700 ? search.current.text + event.key : event.key, time }
      next = available.find((option) => option.title.toLocaleLowerCase().startsWith(search.current.text.toLocaleLowerCase()))
    } else {
      return
    }
    event.preventDefault()
    if (next) {
      setActive(next.id)
      setOpen(true)
    }
  }

  return (
    <div ref={box} className="an-pick" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) { setOpen(false) } }}>
      <button type="button" className="an-plan-select" role="combobox" aria-label={`${label}: ${title}`} aria-haspopup="listbox" aria-expanded={open} aria-controls={id} aria-activedescendant={open ? `${id}-${active}` : undefined} onKeyDown={onKeyDown} onClick={() => { setActive(value); setOpen(!open) }}>
        <b className="an-letter" aria-hidden="true">{letter}</b>
        <span className="an-plan-copy"><span className="an-plan-role">{roleLabel}</span><span className="an-plan-name">{title}</span></span>
        <ChevronDown className="an-plan-chevron" aria-hidden="true" />
      </button>
      {open && <ul id={id} className="an-plan-options" role="listbox" aria-label={label}>
        {(['accepted', 'considered'] as const).map((group) => ordered.some((option) => option.group === group) && (
          <li key={group} role="presentation" className="an-option-group">
            <span className="an-option-heading" aria-hidden="true">{t(`ui.tree.plan.${group}`)}</span>
            <ul role="group" aria-label={t(`ui.tree.plan.${group}`)}>
              {ordered.filter((option) => option.group === group).map((option) => (
                <li key={option.id} id={`${id}-${option.id}`} role="option" aria-selected={option.id === value} aria-disabled={option.id === other} className={option.id === active ? 'is-active' : undefined} onPointerDown={(event) => event.preventDefault()} onClick={() => { if (option.id !== other) { choose(option.id) } }}>
                  <span className="an-option-title">{option.title}{option.baseline && <span className="an-option-badge">{t('ui.tree.plan.baseline')}</span>}</span>
                  {(option.time || option.figures) && <span className="an-option-detail">{[option.time, option.figures].filter(Boolean).join(' · ')}</span>}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>}
    </div>
  )
}

interface PlanSources {
  plan: Plan
  variants: Variant[]
  mine: MineVariant | null
  saved?: SavedPlan[]
  proposal: Plan | null
  treePlans?: TreePlan[]
  kernelTimes?: Record<string, number>
  knownTimes?: Record<string, string>
  baselinePlan?: Plan | null
}

export function planOptions(t: Translator, { plan, variants, mine, saved = [], proposal, treePlans, kernelTimes, knownTimes, baselinePlan }: PlanSources, pair: ShownPair): PlanOption[] {
  const options: PlanOption[] = []
  const add = (id: string, title: string, group: PlanOption['group'] = 'considered', baseline = false, time: string | null = null, figures = '') => {
    if (!options.some((option) => option.id === id)) {
      options.push({ id, title, group, baseline, time, figures })
    }
  }

  if (treePlans) {
    for (const item of treePlans.filter((item) => !item.running)) {
      const group = item.status === 'selected' || item.status === 'executing' ? 'accepted' : 'considered'
      const time = kernelTimes?.[item.id] === undefined ? knownTimes?.[item.id] ?? (item.id === plan.id ? plan.planned_from : null) : hhmm(kernelTimes[item.id])
      add(item.id, item.name, group, item.baseline, time, figureParts(t, item.summary, null).map((part) => part.text).join(' · '))
    }
    if (kernelTimes) {
      if (proposal) add(proposal.id, t('ui.analysis.plan.proposal'))
      add(pair.a, t('ui.analysis.plan.saved'))
      add(pair.b, t('ui.analysis.plan.saved'))
      return options
    }
  }

  for (const item of saved) {
    add(`saved:${item.id}`, item.name, 'considered', false, knownTimes?.[`saved:${item.id}`] ?? null, metricsFigures(t, item.metrics))
  }
  for (const variant of variants) {
    add(variant.plan_id, variant.name || t(`ui.tree.variant.${variant.key}`), 'considered', false, knownTimes?.[variant.plan_id] ?? null, metricsFigures(t, variant.metrics))
  }
  if (mine) {
    add(mine.planId, (plan.id === mine.planId ? plan.name : null) || mine.title || t('ui.tree.plan.mine'), 'considered', false, knownTimes?.[mine.planId] ?? null, metricsFigures(t, mine.metrics))
  }
  if (plan.kind !== 'baseline') {
    add(plan.id, plan.name || t(plan.origin === 'event' ? 'ui.tree.plan.event' : 'ui.tree.plan.current'), 'considered', false, knownTimes?.[plan.id] ?? plan.planned_from, metricsFigures(t, plan.metrics))
  }
  if (proposal) {
    add(proposal.id, t('ui.analysis.plan.proposal'))
  }
  add(BASELINE, t('ui.analysis.plan.baseline'), 'considered', true, knownTimes?.[BASELINE] ?? null, baselinePlan ? metricsFigures(t, baselinePlan.metrics) : '')
  add(pair.a, t('ui.analysis.plan.saved'))
  add(pair.b, t('ui.analysis.plan.saved'))

  return options
}

function metricsFigures(t: Translator, metrics: Metrics): string {
  return figureParts(t, {
    emergencies: metrics.urgent_total > 0 ? metrics.urgent_assigned : null,
    emergencyTotal: metrics.urgent_total,
    placed: metrics.assigned,
    total: metrics.orders_total,
    engineers: metrics.engineers_used,
    km: metrics.distance_total_km,
  }, null).map((part) => part.text).join(' · ')
}
