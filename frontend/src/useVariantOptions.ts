import { useEffect, useMemo } from 'react'

import type { VariantOption } from './components/VariantSchedule'
import type { EventReview } from './derive'
import { MINE_TITLE } from './labels'
import type { BarVariant, MineVariant, Plan, RunningJob, Variant } from './types'
import type { useVariantDetails } from './useVariantDetails'

interface VariantOptionsInput {
  variants: Variant[]
  mine: MineVariant | null
  plan: Plan | null
  details: ReturnType<typeof useVariantDetails>
  review: EventReview | null
  job: RunningJob | null
}

export function useVariantOptions({ variants, mine, plan, details, review, job }: VariantOptionsInput) {
  const barVariants = useMemo<BarVariant[]>(
    () => (variants.length || !plan ? variants : [{ key: 'plan', title: 'План', plan_id: plan.id, metrics: plan.metrics }]),
    [variants, plan],
  )

  const detailOptions = useMemo(() => variantOptions(barVariants, mine, plan?.id ?? null), [barVariants, mine, plan?.id])
  const currentTitle = useMemo(() => variantOptions(barVariants, mine, null).find((o) => o.planId === plan?.id)?.title ?? 'План', [barVariants, mine, plan?.id])
  const closeDetails = details.close
  useEffect(() => closeDetails(), [plan?.id, review, job, closeDetails])

  return { barVariants, detailOptions, currentTitle }
}

function variantOptions(variants: BarVariant[], mine: MineVariant | null, exceptId: string | null): VariantOption[] {
  const options = [
    ...variants.map((v) => ({ planId: v.plan_id, title: v.title })),
    ...(mine ? [{ planId: mine.planId, title: mine.title ?? MINE_TITLE }] : []),
  ]
  return options.filter((option, index) => option.planId !== exceptId && options.findIndex((o) => o.planId === option.planId) === index)
}
