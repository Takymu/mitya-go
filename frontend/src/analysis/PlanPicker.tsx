import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { useEditor, type AnalysisPair } from '../shell/editor-context'
import type { MineVariant, Plan, Variant } from '../types'
import { BASELINE } from '../useComparedPlans'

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
      <PlanSelect letter={t('ui.analysis.pick.before')} label={t('ui.analysis.pick.a')} value={pair.a} other={pair.b} options={options} onChange={(a) => setAnalysisPair({ ...pair, a })} />
      <button type="button" className="an-swap" title={t('ui.analysis.pick.swap')} aria-label={t('ui.analysis.pick.swap')} onClick={() => setAnalysisPair({ a: pair.b, b: pair.a })}>
        ⇄
      </button>
      <PlanSelect letter={t('ui.analysis.pick.after')} label={t('ui.analysis.pick.b')} value={pair.b} other={pair.a} options={options} onChange={(b) => setAnalysisPair({ ...pair, b })} />
    </div>
  )
}

interface PlanSelectProps {
  letter: string
  label: string
  value: string
  other: string
  options: PlanOption[]
  onChange: (id: string) => void
}

function PlanSelect({ letter, label, value, other, options, onChange }: PlanSelectProps) {
  return (
    <label className="an-pick">
      <b className="an-letter" aria-hidden>
        {letter}
      </b>
      <select aria-label={label} value={value} onChange={(event) => onChange(event.target.value)}>
        {options.map((option) => (
          <option key={option.id} value={option.id} disabled={option.id === other}>
            {option.title}
          </option>
        ))}
      </select>
    </label>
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
