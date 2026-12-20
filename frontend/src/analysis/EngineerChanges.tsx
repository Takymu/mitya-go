import { useMemo, useState } from 'react'
import { ChevronRight, X } from 'lucide-react'

import { formatNumber } from '../i18n/format'
import type { Plan, Scenario } from '../types'
import { engineerChanges, type OrderChange } from './engineer-changes'
import { useAnalysisT } from './i18n'
import './engineer-changes.css'

interface EngineerChangesProps {
  before: Plan
  after: Plan
  scenario: Scenario
  onClose: () => void
}

export function EngineerChanges({ before, after, scenario, onClose }: EngineerChangesProps) {
  const t = useAnalysisT()
  const [showAll, setShowAll] = useState(false)
  const rows = useMemo(() => engineerChanges(before, after, scenario), [before, after, scenario])
  const names = useMemo(() => new Map(scenario.engineers.map((engineer) => [engineer.id, engineer.name])), [scenario])
  const visible = showAll ? rows : rows.filter((row) => row.changes.length > 0 || row.minutesDelta !== 0 || row.kmDelta !== 0)
  const name = (id: string | null, present: boolean) => id ? names.get(id) ?? id : t(present ? 'ui.analysis.changes.unplaced' : 'ui.analysis.changes.added')
  const signed = (value: number, unit: 'minutes' | 'km') => {
    const amount = formatNumber(Math.abs(value), unit === 'km' ? 1 : 0)
    return `${value > 0 ? '+' : value < 0 ? '−' : ''}${t(`ui.analysis.changes.${unit}`, { value: amount })}`
  }
  const orderLine = (change: OrderChange) => {
    if (change.kind === 'lost') {
      const what = change.after
        ? t('ui.analysis.changes.order.lost', { name: name(change.after.engineer, true) })
        : t(change.afterPresent ? 'ui.analysis.changes.order.unplaced' : 'ui.analysis.changes.order.removed')
      return <><span className="ec-minus">{change.id}</span> {change.before?.stop.start} · {what}</>
    }
    if (change.kind === 'gained') {
      const what = change.before
        ? t('ui.analysis.changes.order.gained', { name: name(change.before.engineer, true) })
        : t(change.beforePresent ? 'ui.analysis.changes.order.from-unplaced' : 'ui.analysis.changes.order.new')
      return <><span className="ec-plus">{change.id}</span> {change.after?.stop.start} · {what}</>
    }
    const moved = t('ui.analysis.changes.order.shifted', { before: change.before?.stop.start ?? '', after: change.after?.stop.start ?? '' })
    return <><span className="ec-shift">{change.id}</span> · {moved}{change.before?.stop.seq !== change.after?.stop.seq && <>, {t('ui.analysis.changes.position', { before: change.before?.stop.seq ?? 0, after: change.after?.stop.seq ?? 0 })}</>}</>
  }

  return (
    <section className="ec" aria-label={t('ui.analysis.schedule.title')}>
      <header className="ec-head">
        <h2>{t('ui.analysis.schedule.title')}</h2>
        <label className="ec-filter"><input type="checkbox" checked={showAll} onChange={(event) => setShowAll(event.target.checked)} />{t('ui.analysis.changes.all')}</label>
        <button type="button" className="ec-close" onClick={onClose} aria-label={t('ui.analysis.changes.close')}><X size="var(--icon-m)" strokeWidth="var(--line-2)" aria-hidden /></button>
      </header>
      {visible.length === 0 ? <p className="ec-empty">{t('ui.analysis.changes.empty')}</p> : (
        <div className="ec-rows">
          {visible.map((row) => {
            const lost = new Map<string, number>()
            const gained = new Map<string, number>()
            let shifted = 0
            for (const change of row.changes) {
              if (change.kind === 'lost') {
                const target = change.after?.engineer ?? (change.afterPresent ? 'unplaced' : 'removed')
                lost.set(target, (lost.get(target) ?? 0) + 1)
              } else if (change.kind === 'gained') {
                const source = change.before?.engineer ?? (change.beforePresent ? 'unplaced' : 'added')
                gained.set(source, (gained.get(source) ?? 0) + 1)
              } else {
                shifted += 1
              }
            }
            const sumLost = (id: string, count: number) => id === 'unplaced' ? t('ui.analysis.changes.sum.unplaced', { count }) : id === 'removed' ? t('ui.analysis.changes.sum.removed', { count }) : t('ui.analysis.changes.sum.lost', { count, name: name(id, true) })
            const sumGained = (id: string, count: number) => id === 'unplaced' ? t('ui.analysis.changes.sum.from-unplaced', { count }) : id === 'added' ? t('ui.analysis.changes.sum.new', { count }) : t('ui.analysis.changes.sum.gained', { count, name: name(id, true) })
            return (
              <details className="ec-row" key={row.id}>
                <summary>
                  <ChevronRight className="ec-chevron" size="var(--icon-m)" strokeWidth="var(--line-2)" aria-hidden />
                  <span className="ec-name">{row.name}</span>
                  <span className="ec-summary">
                    {[...lost].map(([id, count]) => <span className="ec-transfer ec-minus" key={`lost-${id}`}>{sumLost(id, count)}</span>)}
                    {[...gained].map(([id, count]) => <span className="ec-transfer ec-plus" key={`gained-${id}`}>{sumGained(id, count)}</span>)}
                    {shifted > 0 && <span className="ec-shift">{t('ui.analysis.changes.sum.shifted', { count: shifted })}</span>}
                  </span>
                  <span className={`ec-metric ${row.minutesDelta > 0 ? 'ec-plus' : row.minutesDelta < 0 ? 'ec-minus' : ''}`}>{signed(row.minutesDelta, 'minutes')}</span>
                  <span className={`ec-metric ${row.kmDelta > 0 ? 'ec-plus' : row.kmDelta < 0 ? 'ec-minus' : ''}`}>{signed(row.kmDelta, 'km')}</span>
                </summary>
                {row.changes.length > 0 && <ul className="ec-orders">{row.changes.map((change) => <li key={`${change.kind}-${change.id}`}>{orderLine(change)}</li>)}</ul>}
              </details>
            )
          })}
        </div>
      )}
    </section>
  )
}
