import { ArrowLeftRight, ChevronDown } from 'lucide-react'
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'

import type { Translator } from '../i18n/i18n'
import { useEditor, type AnalysisPair } from '../shell/editor-context'
import type { MineVariant, Plan, Variant } from '../types'
import { BASELINE } from '../useComparedPlans'
import { useAnalysisT as useT } from './i18n'

export interface ShownPair {
  a: string
  b: string
}

export interface PlanOption {
  id: string
  title: string
}

export function shownPair(pair: AnalysisPair, currentId: string, proposalId: string | null): ShownPair {
  if (proposalId !== null && pair.a === null && pair.b === null) {
    return { a: currentId, b: proposalId }
  }

  return { a: pair.a ?? BASELINE, b: pair.b ?? currentId }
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
  const id = useId()
  const box = useRef<HTMLDivElement>(null)
  const search = useRef({ text: '', time: 0 })
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(value)
  const available = options.filter((option) => option.id !== other)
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
        {options.map((option) => (
          <li key={option.id} id={`${id}-${option.id}`} role="option" aria-selected={option.id === value} aria-disabled={option.id === other} className={option.id === active ? 'is-active' : undefined} onPointerDown={(event) => event.preventDefault()} onClick={() => { if (option.id !== other) { choose(option.id) } }}>{option.title}</li>
        ))}
      </ul>}
    </div>
  )
}

interface PlanSources {
  plan: Plan
  variants: Variant[]
  mine: MineVariant | null
  proposal: Plan | null
}

export function planOptions(t: Translator, { plan, variants, mine, proposal }: PlanSources, pair: ShownPair): PlanOption[] {
  const options: PlanOption[] = []
  const add = (id: string, title: string) => {
    if (!options.some((option) => option.id === id)) {
      options.push({ id, title })
    }
  }

  const currentTitle = variants.find((variant) => variant.plan_id === plan.id)?.title ?? mine?.title
  add(plan.id, currentTitle ? t('ui.analysis.plan.currentNamed', { title: currentTitle }) : t('ui.analysis.plan.current'))
  if (proposal) {
    add(proposal.id, t('ui.analysis.plan.proposal'))
  }
  for (const variant of variants) {
    add(variant.plan_id, variant.title)
  }
  if (mine) {
    add(mine.planId, mine.title ?? t('ui.analysis.plan.mine'))
  }
  add(BASELINE, t('ui.analysis.plan.baseline'))
  add(pair.a, t('ui.analysis.plan.saved'))
  add(pair.b, t('ui.analysis.plan.saved'))

  return options
}
