import { useEngineerColor } from '../colors'
import { EngineerRoute } from '../lists/EngineerList'
import { MiniSchedule } from '../components/MiniSchedule'
import { EngineerDetails } from '../components/Stage2Details'
import { TransportIcon } from '../components/TransportIcon'
import { ordersById } from '../derive'
import { useT } from '../i18n/I18nProvider'
import { SKILL_RU, TRANSPORT_RU } from '../labels'
import { useEditor } from '../shell/editor-context'
import { dayRange, STATUS_RU, type EngineerState } from '../sim'
import { Slot } from '../slots/Slot'
import { hhmm } from '../time'
import { markAge, realEngineerState } from '../day/real-day'
import { useRealDay } from '../day/use-real-day'
import { TagEditor } from './TagEditor'
import { KernelExplanations } from './KernelExplanations'
import type { Engineer } from '../types'

export interface FieldMarkView {
  lastSeenS: number
  stale: boolean
  minutes: number | null
}

interface FactsProps {
  engineer: Engineer
  state: EngineerState | null
  unavailable: boolean
  planLabel: string | null
  mark: FieldMarkView | null
}

function Facts({ engineer, state, unavailable, planLabel, mark }: FactsProps) {
  const t = useT()
  const shift = t('ui.planning.shift', { start: engineer.shift_start, end: engineer.shift_end })

  return (
    <div className="job-facts" tabIndex={0} data-context-kind="engineer" data-context-id={engineer.id}>
      {planLabel && (
        <div className="job-tags">
          <span className="tag">{planLabel}</span>
        </div>
      )}
      <div className="fact">
        <TransportIcon transport={engineer.transport} />
        <span>{[TRANSPORT_RU[engineer.transport], shift, engineer.reserve && t('ui.planning.engineers.reserveTag')].filter(Boolean).join(' · ')}</span>
      </div>
      <div className="fact-line muted">{engineer.skills.map((skill) => SKILL_RU[skill].toLowerCase()).join(', ')}</div>
      {state && (
        <div className="fact">
          <span className={`status s-${state.status}`}>{STATUS_RU[state.status]}</span>
          {state.activity && <span>{state.activity}</span>}
          <span className="muted">{t('ui.planning.engineer.done', { done: state.done, total: state.total })}</span>
        </div>
      )}
      {!state && unavailable && <div className="fact warn-text">{t('ui.planning.engineers.off')}</div>}
      {mark && <FieldMark mark={mark} />}
    </div>
  )
}

export function FieldMark({ mark }: { mark: FieldMarkView }) {
  const t = useT()

  return (
    <>
      <div className="fact muted">{t('ui.day.field.mark', { time: hhmm(Math.floor(mark.lastSeenS / 60)) })}</div>
      {mark.stale && <div className="fact warn-text">{t('ui.day.field.offline', { minutes: mark.minutes ?? 0 })}</div>}
    </>
  )
}

export function EngineerCard({ engineerId, planLabel }: { engineerId: string; planLabel: string | null }) {
  const { view, map, cursor, changes, now, actions, kernelDayId } = useEditor()
  const real = useRealDay()
  const colorOf = useEngineerColor()
  const t = useT()
  const scenario = view.workspaceScenario
  const plan = view.workspacePlan
  const engineer = scenario?.engineers.find((candidate) => candidate.id === engineerId)
  if (!scenario || !engineer) {
    return null
  }

  const color = colorOf(engineer.id)
  const route = plan?.routes.find((candidate) => candidate.engineer_id === engineer.id)
  const actual = real.day?.actual[engineer.id]
  const facts = real.field?.engineers[engineer.id]
  const state = !plan ? null : real.active
    ? real.day === null ? null : realEngineerState(engineer.id, facts, actual, new Set(route?.stops.map((stop) => stop.order_id)).size, real.planned?.[engineer.id])
    : (view.simMode ? view.simView.byId[engineer.id] : cursor?.engineers[engineer.id]) ?? null
  const unavailable = real.active ? false : (view.simMode ? view.simView.unavailable : changes.unavailable).has(engineer.id)
  const seenS = facts?.last_mark_s ?? null
  const age = real.day !== null && seenS !== null ? markAge(real.day.at_s, seenS) : null
  const mark = seenS !== null && age ? { lastSeenS: seenS, stale: age.stale, minutes: age.minutes } : null

  return (
    <div className="panel" aria-label={engineer.name}>
      <div className="panel-scroll">
        <Facts engineer={engineer} state={state} unavailable={unavailable} planLabel={planLabel} mark={mark} />
        <TagEditor kind="engineer" id={engineer.id} />
        {kernelDayId !== null && plan && <KernelExplanations dayId={kernelDayId} planId={plan.id} engineerId={engineer.id} />}
        {plan && <div className="in-load" aria-label={t('ui.planning.engineer.load')}>
          <MiniSchedule engineer={engineer} route={route} range={dayRange(scenario, plan.routes)} color={color} />
        </div>}
        {route && route.stops.length > 0 && <EngineerRoute route={route} color={color} orders={ordersById(scenario)} selectedOrder={map.selectedOrder} onSelectOrder={map.selectOrder} />}
        <EngineerDetails engineer={engineer} plan={plan} now={real.day ? Math.floor(real.day.at_s / 60) : now} onChange={plan && !planLabel ? actions.changeSettings : undefined} />
        <Slot name="engineer-card" />
      </div>
    </div>
  )
}
