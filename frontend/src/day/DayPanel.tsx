import { useContext, useEffect, useRef } from 'react'

import { cx } from '../classes'
import { SimulationEventForm } from '../components/SimulationEventForm'
import { useT } from '../i18n/I18nProvider'
import { engineerName } from '../labels'
import { PresenceBadge } from '../plugins/engineer-link/EngineerLinkSection'
import { usePresence, type Presence } from '../plugins/engineer-link/presence'
import { eventKindTitle } from '../sim'
import { EditorContext, useEditor } from '../shell/editor-context'
import { useActiveTool } from '../tools/registry'
import type { EventKind } from '../types'
import { AlertFeed } from './AlertFeed'
import { dayAlerts, type AlertTarget } from './alerts'
import { useDayMode } from './day-mode'
import { DecisionCard, DriftCard } from './DecisionCard'
import { useDayDrift, type DayDrift } from './drift'
import { useRealDay } from './use-real-day'
import { EMERGENCY_TOOL, setEmergencyTool } from './emergency-tool'
import './day.css'

const EVENT_KINDS: EventKind[] = ['urgent_order', 'new_order', 'cancel_order', 'engineer_unavailable', 'engineer_delayed']

export function DayPanel() {
  const { kernelDayId, kernel, kernelDay } = useEditor()
  const drift = useDayDrift(kernelDayId, kernelDayId !== null && kernel.state === 'on')
  const mode = useDayMode(kernel)
  if (kernelDay && mode === 'execution') {
    return <ExecutionPanel drift={drift} />
  }
  return <SimulationPanel drift={drift} />
}

export function RecoveryDecision() {
  const editor = useContext(EditorContext)
  return editor?.review && editor.recoveryPlanId ? <PendingRecoveryDecision /> : null
}

function PendingRecoveryDecision() {
  const { review } = useEditor()
  const feed = useDayFeed()
  return review && feed?.decision ? <DecisionCard review={review} alert={feed.decision} onPick={feed.pick} /> : null
}

function SimulationPanel({ drift }: { drift: DayDrift }) {
  const { review, kernelDayId, activePlanId } = useEditor()
  const feed = useDayFeed(drift)
  const panel = useRef<HTMLDivElement>(null)
  const decided = useRef(false)

  useEffect(() => {
    if (decided.current && !review) {
      panel.current?.querySelector<HTMLElement>('.dy-journal .dy-alert')?.focus()
    }
    decided.current = review !== null
  }, [review])

  if (!feed) {
    return null
  }
  const { decision, sections, pick } = feed

  return (
    <div ref={panel} className="dy-panel">
      {drift.drift && drift.open ? (
        <DriftCard drift={drift.drift} dayId={kernelDayId} currentPlanId={activePlanId} onAccept={() => void drift.accept()} onDismiss={drift.dismiss} />
      ) : review && decision ? (
        <DecisionCard review={review} alert={decision} onPick={pick} />
      ) : (
        <AddEvent />
      )}
      <AlertFeed sections={sections} onPick={pick} />
    </div>
  )
}

function useDayFeed(drift?: DayDrift) {
  const { sim, view, review, selectOrder, selectEngineer } = useEditor()
  const plan = view.workspacePlan
  const scenario = view.workspaceScenario
  if (!plan || !scenario) {
    return null
  }

  const pick = (target: AlertTarget) => {
    if (target.kind === 'drift') {
      drift?.show()
    } else if (target.kind === 'order') {
      selectOrder(target.id)
    } else {
      selectEngineer(target.id)
    }
  }
  const all = dayAlerts({ plan, scenario, review: review?.record.event ?? null, events: sim.events, drift: drift?.drift ?? null })
  const decision = all.find((section) => section.group === 'decision')?.alerts.find((alert) => alert.target?.kind !== 'drift')
  const sections = all
    .map((section) => ({ ...section, alerts: section.alerts.filter((alert) => alert !== decision) }))
    .filter((section) => section.alerts.length > 0)
  return { decision, sections, pick }
}

function AddEvent() {
  const { sim, view } = useEditor()
  const t = useT()
  const emergency = useActiveTool()?.id === EMERGENCY_TOOL
  const { simView, workspacePlan, workspaceScenario } = view
  const { form, setForm, setPicked } = simView

  const choose = (kind: EventKind) => {
    setPicked(null)
    if (kind === 'urgent_order') {
      setEmergencyTool(!emergency)
      return
    }
    setEmergencyTool(false)
    setForm(form === kind ? null : kind)
  }

  return (
    <section className="dy-add" aria-label={t('ui.day.add.title', { time: sim.clockLabel })}>
      <h3 className="dy-group-title">{t('ui.day.add.title', { time: sim.clockLabel })}</h3>
      <div className="dy-kinds">
        {EVENT_KINDS.map((kind) => (
          <button key={kind} type="button" className={`ghost small ${form === kind ? 'active' : ''}`} aria-pressed={form === kind} disabled={sim.busy} onClick={() => choose(kind)}>
            {eventKindTitle(kind)}
            {kind === 'urgent_order' && <kbd className="dy-key">E</kbd>}
          </button>
        ))}
      </div>
      {form && workspacePlan && workspaceScenario && (
        <SimulationEventForm
          key={form}
          kind={form}
          plan={workspacePlan}
          scenario={workspaceScenario}
          clock={sim.clock}
          states={simView.states}
          picked={simView.picked}
          busy={sim.busy}
          onCancel={() => {
            if (form === 'urgent_order') {
              setEmergencyTool(false)
              setForm(null)
              setPicked(null)
            } else {
              setForm(null)
            }
          }}
          onAdd={(event) => {
            sim.add(event)
            setEmergencyTool(false)
            setForm(null)
            setPicked(null)
          }}
        />
      )}
    </section>
  )
}

export function RealDayEmergency() {
  const { view, sim, applyEvent } = useEditor()
  const real = useRealDay()
  const t = useT()
  const emergency = useActiveTool()?.id === EMERGENCY_TOOL
  const { simView, workspacePlan, workspaceScenario } = view
  const { form, setForm, setPicked } = simView
  const clock = real.day === null ? null : real.day.clock_s / 60

  const close = () => {
    setEmergencyTool(false)
    setForm(null)
    setPicked(null)
  }

  return (
    <section className="dy-add" aria-label={t('ui.day.add.emergency')}>
      <h3 className="dy-group-title">{t('ui.day.add.emergency')}</h3>
      <div className="dy-kinds">
        <button
          type="button"
          className={`ghost small ${form === 'urgent_order' ? 'active' : ''}`}
          aria-pressed={emergency}
          disabled={clock === null || sim.busy}
          onClick={() => {
            if (form === 'urgent_order') {
              close()
              return
            }
            setEmergencyTool(!emergency)
          }}
        >
          {eventKindTitle('urgent_order')}
          <kbd className="dy-key">E</kbd>
        </button>
      </div>
      {form === 'urgent_order' && clock !== null && workspacePlan && workspaceScenario && (
        <SimulationEventForm
          key={form}
          kind={form}
          plan={workspacePlan}
          scenario={workspaceScenario}
          clock={clock}
          states={simView.states}
          picked={simView.picked}
          busy={sim.busy}
          onCancel={close}
          onAdd={(event) => {
            close()
            void applyEvent(event).catch(() => undefined)
          }}
        />
      )}
    </section>
  )
}

function ExecutionPanel({ drift }: { drift: DayDrift }) {
  const { kernelDayId, activePlanId, scenario, selection, selectEngineer, openRecovery, review } = useEditor()
  const t = useT()
  const presence = usePresence(kernelDayId, null)
  const feed = useDayFeed(drift)
  const people = Array.isArray(presence) ? [...presence].sort((a, b) => presenceRank(a) - presenceRank(b)) : []
  const online = people.filter((item) => item.online).length

  return (
    <div className="dy-panel">
      {drift.drift && drift.open ? (
        <DriftCard drift={drift.drift} dayId={kernelDayId} currentPlanId={activePlanId} onAccept={() => void drift.accept()} onDismiss={drift.dismiss} />
      ) : review && feed?.decision ? (
        <DecisionCard review={review} alert={feed.decision} onPick={feed.pick} />
      ) : (
        <RealDayEmergency />
      )}
      <section className="dy-group" aria-label={t('ui.day.execution.title')}>
        <h3 className="dy-group-title">{presence === null ? t('ui.day.execution.title') : t('ui.day.execution.online', { online, total: people.length })}</h3>
        {presence instanceof Error && <p className="dy-alert-text">{t('ui.day.execution.failed')}</p>}
        <ol className="dy-alerts">
          {people.map((item) => (
            <li key={item.engineer_id}>
              <button type="button" className={cx('dy-alert', item.linked && !item.online ? 'warn' : 'info', selection.engineers.includes(item.engineer_id) && 'on')} onClick={() => selectEngineer(item.engineer_id)}>
                <span className="dy-alert-main">
                  <span className="dy-alert-title">{engineerName(scenario?.engineers ?? [], item.engineer_id)}</span>
                  <PresenceBadge item={item} />
                </span>
              </button>
            </li>
          ))}
        </ol>
      </section>
      {openRecovery && (
        <button type="button" className="dy-recovery" onClick={openRecovery}>
          {t('ui.recovery.title')}
        </button>
      )}
      {feed && <AlertFeed sections={feed.sections} onPick={feed.pick} />}
    </div>
  )
}

function presenceRank(item: Presence): number {
  if (item.online) {
    return 2
  }
  return item.linked ? 0 : 1
}
