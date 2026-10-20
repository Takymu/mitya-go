import { useMemo } from 'react'

import { useT } from '../i18n/I18nProvider'
import type { Plan, Scenario } from '../types'
import { changesBetween } from '../variant-diff'
import { ReviewSchedule } from './ReviewSchedule'

export interface VariantOption {
  planId: string
  title: string
}

interface VariantScheduleProps {
  scenario: Scenario
  before: Plan
  after: Plan
  title: string
  selectedOrder?: string | null
  selectedEngineer?: string | null
  onSelectOrder?: (orderId: string) => void
  onSelectEngineer?: (engineerId: string | null) => void
  onClose: () => void
}

export function VariantSchedule({ scenario, before, after, title, selectedOrder, selectedEngineer, onSelectOrder, onSelectEngineer, onClose }: VariantScheduleProps) {
  const t = useT()
  const changes = useMemo(() => changesBetween(before, after), [before, after])

  return (
    <ReviewSchedule
      title={title}
      label={t('ui.analysis.schedule.label')}
      before={before}
      after={after}
      changes={changes}
      scenario={scenario}
      selectedOrder={selectedOrder}
      selectedEngineer={selectedEngineer}
      onSelectOrder={onSelectOrder}
      onSelectEngineer={onSelectEngineer}
      onClose={onClose}
    />
  )
}
