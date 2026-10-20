import { useEffect, useRef } from 'react'

import { cx } from '../classes'
import { SimulationEventForm } from '../components/SimulationEventForm'
import { useT } from '../i18n/I18nProvider'
import { engineerName } from '../labels'
import { PresenceBadge } from '../plugins/engineer-link/EngineerLinkSection'
import { usePresence, type Presence } from '../plugins/engineer-link/presence'
import { eventKindTitle } from '../sim'
import { useEditor } from '../shell/editor-context'
import { useActiveTool } from '../tools/registry'
import type { EventKind } from '../types'
import { AlertFeed } from './AlertFeed'
import { dayAlerts, type AlertTarget } from './alerts'
import { useDayMode } from './day-mode'
import { DecisionCard } from './DecisionCard'
import { EMERGENCY_TOOL, setEmergencyTool } from './emergency-tool'
import './day.css'

const EVENT_KINDS: EventKind[] = ['urgent_order', 'new_order', 'cancel_order', 'engineer_unavailable', 'engineer_delayed']

export function DayPanel() {
  const { kernel } = useEditor()
  if (useDayMode(kernel) === 'execution') {
    return <ExecutionPanel />
  }
  return <SimulationPanel />
}

function SimulationPanel() {
  const { review } = useEditor()
  const feed = useDayFeed()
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
      {review && decision ? <DecisionCard review={review} alert={decision} onPick={pick} /> : <AddEvent />}
      <AlertFeed sections={sections} onPick={pick} />
    </div>
  )
}

function useDayFeed() {
  const { sim, view, review, selectOrder, selectEngineer } = useEditor()
  const plan = view.workspacePlan
  const scenario = view.workspaceScenario
  if (!plan || !scenario) {
    return null
  }

  const pick = (target: AlertTarget) => (target.kind === 'order' ? selectOrder(target.id) : selectEngineer(target.id))
  const all = dayAlerts({ plan, scenario, review: review?.record.event ?? null, events: sim.events })
  const decision = all.find((section) => section.group === 'decision')?.alerts[0]
  const sections = all.filter((section) => section.group !== 'decision')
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
          onCancel={() => (form === 'urgent_order' ? setEmergencyTool(false) : setForm(null))}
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

function ExecutionPanel() {
  const { dayId, scenario, selection, selectEngineer } = useEditor()
  const t = useT()
  const presence = usePresence(dayId, null)
  const feed = useDayFeed()
  const people = Array.isArray(presence) ? [...presence].sort((a, b) => presenceRank(a) - presenceRank(b)) : []
  const online = people.filter((item) => item.online).length

  return (
    <div className="dy-panel">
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
