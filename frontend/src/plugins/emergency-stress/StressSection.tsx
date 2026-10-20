import { useEffect, useRef, useState } from 'react'

import { displayAddress } from '../../derive'
import { formatTime } from '../../i18n/format'
import { useT } from '../../i18n/I18nProvider'
import { cancelOperation, KernelError, operation as readOperation, query, startOperation } from '../../kernel/client'
import type { Message, Operation } from '../../kernel/types'
import { useEditor } from '../../shell/editor-context'
import type { SlotProps } from '../../slots/types'
import { gridOf, parseReport, REPORT, RUN, severityOf, worstCell, type StressCell, type StressReport } from './report'
import './stress.css'

const POLL_MS = 500

export function StressSection({ dayId, planId, planVersion }: SlotProps) {
  const t = useT()
  const { view, focusOrder } = useEditor()
  const [loaded, setLoaded] = useState<{ key: string; report: StressReport | null }>({ key: '', report: null })
  const [operation, setOperation] = useState<Operation | null>(null)
  const [failure, setFailure] = useState<Message | null>(null)
  const [reportFailure, setReportFailure] = useState<Message | null>(null)
  const [pollFailure, setPollFailure] = useState(false)
  const [starting, setStarting] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [reload, setReload] = useState(0)
  const scope = useRef(0)
  const activeRun = useRef<Operation | null>(null)
  const startingRun = useRef(false)
  const running = operation?.state === 'running'

  useEffect(() => {
    setOperation(null)
    setFailure(null)
    setPollFailure(false)
    setStarting(false)
    return () => {
      scope.current += 1
      if (activeRun.current?.state === 'running') {
        void cancelOperation(activeRun.current.id).catch(() => undefined)
      }
      activeRun.current = null
      startingRun.current = false
    }
  }, [dayId, planId])

  useEffect(() => {
    if (dayId === null || planId === null) {
      return
    }
    let alive = true
    const key = `${dayId}:${planId}`
    setReportFailure(null)
    query<unknown>(REPORT, { day_id: dayId, plan_id: planId }).then(
      (value) => {
        if (alive) {
          setLoaded({ key, report: parseReport(value) })
        }
      },
      (error: unknown) => {
        if (alive) {
          setReportFailure(reasonOf(error))
          setExpanded(true)
        }
      },
    )
    return () => {
      alive = false
    }
  }, [dayId, planId, planVersion, reload])

  useEffect(() => {
    if (!running || operation === null) {
      return
    }
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    const poll = (id: string) => {
      readOperation(id).then(
        (next) => {
          if (!alive) {
            return
          }
          activeRun.current = next.state === 'running' ? next : null
          setPollFailure(false)
          setOperation(next)
          if (next.state === 'running') {
            timer = setTimeout(poll, POLL_MS, id)
          }
        },
        () => {
          if (!alive) {
            return
          }
          setPollFailure(true)
          timer = setTimeout(poll, POLL_MS, id)
        },
      )
    }
    timer = setTimeout(poll, POLL_MS, operation.id)
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [operation?.id, operation?.state])

  useEffect(() => {
    if (operation?.state === 'done') {
      setReload((value) => value + 1)
    }
  }, [operation?.state, operation?.id])

  if (dayId === null || planId === null) {
    return null
  }
  const report = loaded.key === `${dayId}:${planId}` ? loaded.report : null
  const stale = report !== null && (report.stale || (planVersion !== null && report.version !== planVersion))
  const grid = report === null ? null : gridOf(report, (orderId) => addressOf(view, orderId))
  const worst = report === null ? null : worstCell(report)
  const message = failure ?? (operation?.state === 'failed' ? operation.message : null)

  const start = () => {
    if (running || startingRun.current) {
      return
    }
    startingRun.current = true
    const currentScope = scope.current
    setStarting(true)
    setExpanded(true)
    setFailure(null)
    setPollFailure(false)
    startOperation(RUN, { day_id: dayId, plan_id: planId, expected_version: planVersion }).then(
      (next) => {
        if (scope.current !== currentScope) {
          if (next.state === 'running') {
            void cancelOperation(next.id).catch(() => undefined)
          }
          return
        }
        activeRun.current = next.state === 'running' ? next : null
        setOperation(next)
        startingRun.current = false
        setStarting(false)
      },
      (error: unknown) => {
        if (scope.current === currentScope) {
          startingRun.current = false
          setStarting(false)
          setFailure(reasonOf(error))
        }
      },
    )
  }
  const stop = () => {
    if (operation === null) {
      return
    }
    setFailure(null)
    cancelOperation(operation.id).then(
      (next) => {
        activeRun.current = next.state === 'running' ? next : null
        setOperation(next)
      },
      (error: unknown) => setFailure(reasonOf(error)),
    )
  }

  return (
    <section className={`es-section${stale ? ' is-stale' : ''}`} aria-label={t('ui.analysis.stress.title')} aria-busy={running || starting}>
      <header className="es-head">
        <h3>
          <button type="button" className="es-toggle" aria-expanded={expanded} onClick={() => setExpanded((value) => !value)}>
            <svg className="es-chevron" viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 6.5L8 10l3.5-3.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
            {t('ui.analysis.stress.title')}
          </button>
        </h3>
        {running && <progress className="es-progress" max={1} value={operation?.progress ?? undefined} aria-label={t('ui.analysis.stress.progress')} />}
        {running ? (
          <button type="button" className="ghost small" onClick={stop}>{t('ui.analysis.stress.stop')}</button>
        ) : (
          <button type="button" className="small" onClick={start} disabled={starting}>
            {report === null || report.cells.length === 0 ? t('ui.analysis.stress.run') : t('ui.analysis.stress.again')}
          </button>
        )}
      </header>
      {expanded && (
        <div className="es-body">
          {pollFailure && <p className="es-error" role="alert">{t('ui.analysis.stress.connection')}</p>}
          {reportFailure !== null && <p className="es-error" role="alert">{t(reportFailure)}</p>}
          {message !== null && <p className="es-error" role="alert">{t(message)}</p>}
          {stale && <p className="es-stale">{t('emergency-stress.stale')}</p>}
          {worst !== null && <WorstLine cell={worst} address={addressOf(view, worst.order_id)} />}
          {report !== null && report.failed > 0 && <p className="es-failed">{t('emergency-stress.failed', { count: report.failed })}</p>}
          {grid !== null && grid.rows.length > 0 && <StressGrid grid={grid} onPick={focusOrder} />}
        </div>
      )}
    </section>
  )
}

function WorstLine({ cell, address }: { cell: StressCell; address: string }) {
  const t = useT()
  const line = cell.reaction === null
    ? t('emergency-stress.worst-not-served', { at: formatTime(cell.moment) })
    : t('emergency-stress.worst', { at: formatTime(cell.moment), reaction: cell.reaction })
  const lost = cell.lost > 0 ? ` · ${t('emergency-stress.lost', { count: cell.lost })}` : ''

  return <p className="es-worst" title={address}>{`${line}${lost} · ${displayAddress(address)}`}</p>
}

function StressGrid({ grid, onPick }: { grid: ReturnType<typeof gridOf>; onPick: (orderId: string) => void }) {
  const t = useT()

  return (
    <div className="es-grid-wrap">
      <table className="es-grid">
        <thead>
          <tr>
            <th className="es-corner" aria-label={t('ui.analysis.stress.address')} />
            {grid.moments.map((moment) => (
              <th key={moment} className="mono" scope="col">{formatTime(moment)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {grid.rows.map((row) => (
            <tr key={row.orderId}>
              <th className="es-address" scope="row" title={row.address}>{displayAddress(row.address)}</th>
              {row.cells.map((cell, index) => (
                <td key={grid.moments[index]}>
                  {cell === null ? <span className="es-blank" /> : <CellButton cell={cell} address={row.address} onPick={onPick} />}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function CellButton({ cell, address, onPick }: { cell: StressCell; address: string; onPick: (orderId: string) => void }) {
  const t = useT()
  const severity = severityOf(cell)
  const result = cell.failure !== null
    ? t(cell.failure)
    : cell.reaction === null
      ? t('emergency-stress.not-served', { at: formatTime(cell.moment), address })
      : t('emergency-stress.cell', { at: formatTime(cell.moment), address, reaction: cell.reaction })
  const label = [
    cell.failure === null ? null : t('ui.analysis.stress.cellAt', { at: formatTime(cell.moment), address }),
    result,
    cell.lost > 0 ? t('emergency-stress.lost', { count: cell.lost }) : null,
  ].filter(Boolean).join('. ')
  const text = cell.failure !== null
    ? t('ui.analysis.stress.failedCell')
    : cell.reaction === null
      ? t('ui.analysis.stress.notServed')
      : t('ui.analysis.stress.minutes', { value: cell.reaction })

  return (
    <button type="button" className={`es-cell ${severity}`} aria-label={label} title={label} onClick={() => onPick(cell.order_id)}>
      <span>{text}</span>
      {cell.lost > 0 && <span className="es-lost">{`-${cell.lost}`}</span>}
    </button>
  )
}

function addressOf(view: ReturnType<typeof useEditor>['view'], orderId: string): string {
  return view.workspaceScenario?.orders.find((order) => order.id === orderId)?.address ?? orderId
}

function reasonOf(error: unknown): Message {
  return error instanceof KernelError && error.reasons[0] ? error.reasons[0] : { key: 'ui.analysis.stress.failed', params: {} }
}
