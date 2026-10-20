import { useEffect, useState } from 'react'

import { formatNumber, formatPercent, formatTime } from '../../i18n/format'
import { useT } from '../../i18n/I18nProvider'
import { cancelOperation, operation as readOperation, startOperation } from '../../kernel/client'
import type { Operation } from '../../kernel/types'
import type { SlotProps } from '../../slots/types'
import { parseReport, SCAN, type StressReport } from './report'
import './stress.css'

const POLL_MS = 500
const POLL_TRIES = 3

export function StressSection({ dayId, planId }: SlotProps) {
  const t = useT()
  const [current, setCurrent] = useState<Operation | null>(null)
  const [failed, setFailed] = useState(false)
  const [round, setRound] = useState(0)

  useEffect(() => {
    if (planId === null) {
      return
    }
    let alive = true
    let pending: string | null = null
    let timer: ReturnType<typeof setTimeout> | undefined
    let misses = 0

    const settle = (next: Operation) => {
      pending = next.state === 'running' ? next.id : null
      if (!alive) {
        return
      }
      misses = 0
      setCurrent(next)
      if (pending !== null) {
        timer = setTimeout(() => poll(next.id), POLL_MS)
      }
    }
    const poll = (id: string) => {
      readOperation(id).then(settle, () => {
        misses += 1
        if (!alive) {
          return
        }
        if (misses < POLL_TRIES) {
          timer = setTimeout(() => poll(id), POLL_MS)
          return
        }
        setFailed(true)
      })
    }

    setCurrent(null)
    setFailed(false)
    startOperation(SCAN, { day_id: dayId, plan_id: planId }).then(
      (first) => {
        settle(first)
        if (!alive && pending !== null) {
          cancelOperation(pending).catch(() => undefined)
        }
      },
      () => alive && setFailed(true),
    )

    return () => {
      alive = false
      clearTimeout(timer)
      if (pending !== null) {
        cancelOperation(pending).catch(() => undefined)
      }
    }
  }, [dayId, planId, round])

  if (planId === null) {
    return null
  }
  const running = current?.state === 'running' && !failed
  const stop = () => {
    if (current !== null) {
      cancelOperation(current.id).then(setCurrent, () => setFailed(true))
    }
  }
  const report = current?.state === 'done' ? parseReport(current.result) : null
  const broken = failed || current?.state === 'failed' || (current?.state === 'done' && report === null)

  return (
    <section className="es-section" aria-label={t('ui.analysis.stress.title')} aria-busy={running}>
      <header className="es-head">
        <h3>{t('ui.analysis.stress.title')}</h3>
        {(running || current === null) && !failed && <progress className="es-progress" max={1} value={current?.progress ?? undefined} aria-label={t('ui.analysis.stress.progress')} />}
        {running && (
          <button type="button" className="ghost small" onClick={stop}>
            {t('ui.analysis.stress.stop')}
          </button>
        )}
        {!running && (current !== null || failed) && (
          <button type="button" className="small" onClick={() => setRound((value) => value + 1)}>
            {t('ui.analysis.stress.again')}
          </button>
        )}
      </header>
      {broken && <p className="es-error">{current?.message ? t(current.message) : t('ui.analysis.stress.failed')}</p>}
      {report && <StressFacts report={report} />}
    </section>
  )
}

function StressFacts({ report }: { report: StressReport }) {
  const t = useT()

  return (
    <>
      <dl className="es-facts">
        <Fact label={t('ui.analysis.stress.median')} value={t('ui.analysis.stress.minutes', { value: report.reaction_median_min })} />
        <Fact label={t('ui.analysis.stress.p90')} value={t('ui.analysis.stress.minutes', { value: report.reaction_p90_min })} />
        <Fact label={t('ui.analysis.stress.within')} value={formatPercent(report.within_norm)} />
        <Fact label={t('ui.analysis.stress.lost')} value={formatNumber(report.lost_orders)} />
      </dl>
      {report.worst.length > 0 && (
        <table className="table es-worst">
          <thead>
            <tr>
              <th>{t('ui.analysis.stress.at')}</th>
              <th>{t('ui.analysis.stress.address')}</th>
              <th className="num">{t('ui.analysis.stress.reaction')}</th>
              <th>{t('ui.analysis.stress.engineer')}</th>
              <th>{t('ui.analysis.stress.lostOrders')}</th>
            </tr>
          </thead>
          <tbody>
            {report.worst.map((moment) => (
              <tr key={`${moment.at}-${moment.address}`}>
                <td className="mono">{formatTime(moment.at)}</td>
                <td>{moment.address}</td>
                <td className="num mono">{moment.reaction_min === null ? t('ui.analysis.stress.unreached') : t('ui.analysis.stress.minutes', { value: moment.reaction_min })}</td>
                <td>{moment.engineer ?? t('ui.analysis.stress.nobody')}</td>
                <td>{moment.lost_orders.join(', ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}
