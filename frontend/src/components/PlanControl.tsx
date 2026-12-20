import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { OBJECTIVE_LABEL } from '../labels'
import { matchesSetting } from '../settings/search'
import { useEditor } from '../shell/editor-context'
import { balancePhaseS } from '../usePlanningRequests'
import type { Objective, Plan, ScenarioBrief } from '../types'
import './PlanControl.css'

export interface PlanParamsUi {
  objective: Objective
  timeLimit: number
  lunch: boolean
  allowReschedule: boolean
  engineerCount: number | null
  variableDuration: boolean
  startMode: 'existing' | 'mixed' | 'office' | 'home'
}

export const DEFAULT_PARAMS: PlanParamsUi = {
  objective: 'auto',
  timeLimit: 20,
  lunch: false,
  allowReschedule: false,
  engineerCount: null,
  variableDuration: false,
  startMode: 'mixed',
}

const START_MODES: PlanParamsUi['startMode'][] = ['mixed', 'existing', 'office', 'home']
const ENGINEERS_MIN = 6
const ENGINEERS_MAX = 20
const ENGINEERS_FALLBACK = 12

interface PlanControlProps {
  brief: ScenarioBrief | undefined
  params: PlanParamsUi
  onParams: (params: PlanParamsUi) => void
  plan: Plan | null
  busy: boolean
  onPlan: () => void
  onContinue?: () => void
}

export function isChanged(params: PlanParamsUi): boolean {
  return (Object.keys(DEFAULT_PARAMS) as (keyof PlanParamsUi)[]).some((key) => params[key] !== DEFAULT_PARAMS[key])
}

export function PlanControl({ brief, params, busy, onPlan }: PlanControlProps) {
  const t = useT()
  const { dialogs } = useEditor()
  const settings = t('ui.settings.control.settings')

  return (
    <div className="plan-control">
      <div className="plan-split">
        <button type="button" className="primary plan-btn" disabled={busy || !brief} onClick={onPlan}>
          <span className="plan-btn-title">{t('ui.settings.control.plan')}</span>
          <span className="plan-btn-sub">{paramsSummary(t, params)}</span>
        </button>
        <button
          type="button"
          className="primary plan-arrow"
          aria-label={settings}
          aria-haspopup="dialog"
          title={settings}
          onClick={() => dialogs.openDialog('plan-settings')}
        >
          <SlidersGlyph />
          {isChanged(params) && <i className="badge-dot" />}
        </button>
      </div>
    </div>
  )
}

const PARAM_LABELS = { objective: 'objective', timeLimit: 'time', engineerCount: 'engineers', startMode: 'start', variableDuration: 'complexity', lunch: 'lunch', allowReschedule: 'reschedule' } as const

export function matchingPlanParams(t: Translator, query: string, kernel: boolean): (keyof PlanParamsUi)[] {
  return (Object.keys(PARAM_LABELS) as (keyof PlanParamsUi)[]).filter((name) =>
    (!kernel || name !== 'allowReschedule') && matchesSetting(query, t(`ui.settings.params.${PARAM_LABELS[name]}`), t(`ui.settings.params.${PARAM_LABELS[name]}.description`)),
  )
}

export function PlanParamsFields({ brief, params, onParams, kernel = false, query = '', objectives }: Pick<PlanControlProps, 'brief' | 'params' | 'onParams'> & { kernel?: boolean; query?: string; objectives?: readonly Objective[] }) {
  const t = useT()
  const set = (patch: Partial<PlanParamsUi>) => onParams({ ...params, ...patch })
  const balance = kernel || objectives?.length === 0 ? 0 : balancePhaseS(params.objective)
  const reserve = params.objective === 'rating_priority'
  const fixedEngineers = reserve || (kernel && params.objective === 'min_engineers')
  const fields = matchingPlanParams(t, query, kernel)

  return (
    <div className="pc-fields">
      {fields.includes('objective') && objectives?.length !== 0 && (
        <label className="field">
          <span className="field-label">{t('ui.settings.params.objective')}</span>
          <select value={params.objective} onChange={(e) => set({ objective: e.target.value as Objective })}>
            {Object.entries(OBJECTIVE_LABEL).filter(([value]) => objectives === undefined || objectives.includes(value as Objective)).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      )}
      {reserve && fields.includes('objective') && <p className="pc-note">{t('ui.settings.params.rating')}</p>}
      {fields.includes('timeLimit') && (
        <label className="field">
          <span className="field-label">
            {t('ui.settings.params.time')} <b>{t('ui.settings.params.seconds', { seconds: params.timeLimit })}</b>
            {balance > 0 && ` ${t('ui.settings.params.balance', { seconds: balance })}`}
          </span>
          <input type="range" min={5} max={120} value={params.timeLimit} onChange={(e) => set({ timeLimit: Number(e.target.value) })} />
        </label>
      )}
      {fields.includes('engineerCount') && (
        <label className="field">
          <span className="field-label">
            {t('ui.settings.params.engineers')} <b>{reserve ? t('ui.settings.params.reserve') : params.engineerCount ?? brief?.engineers ?? ' '}</b>
          </span>
          <input
            type="range"
            disabled={fixedEngineers}
            min={brief?.engineers_min ?? ENGINEERS_MIN}
            max={ENGINEERS_MAX}
            value={params.engineerCount ?? brief?.engineers ?? ENGINEERS_FALLBACK}
            onChange={(e) => set({ engineerCount: Number(e.target.value) })}
          />
        </label>
      )}
      {fields.includes('startMode') && (
        <label className="field">
          <span className="field-label">{t('ui.settings.params.start')}</span>
          <select value={params.startMode} onChange={(e) => set({ startMode: e.target.value as PlanParamsUi['startMode'] })}>
            {START_MODES.map((mode) => (
              <option key={mode} value={mode}>
                {t(`ui.settings.params.start.${mode}`)}
              </option>
            ))}
          </select>
        </label>
      )}
      {fields.includes('variableDuration') && (
        <label className="check">
          <input type="checkbox" checked={params.variableDuration} onChange={(e) => set({ variableDuration: e.target.checked })} />
          {t('ui.settings.params.complexity')}
        </label>
      )}
      {fields.includes('lunch') && (
        <label className="check">
          <input type="checkbox" checked={params.lunch} onChange={(e) => set({ lunch: e.target.checked })} />
          {t('ui.settings.params.lunch')}
        </label>
      )}
      {fields.includes('allowReschedule') && (
        <label className="check">
            <input type="checkbox" checked={params.allowReschedule} onChange={(e) => set({ allowReschedule: e.target.checked })} />
            {t('ui.settings.params.reschedule')}
        </label>
      )}
    </div>
  )
}

function paramsSummary(t: Translator, params: PlanParamsUi): string {
  const extra = balancePhaseS(params.objective)
  const seconds = extra ? `${params.timeLimit} + ${extra}` : params.timeLimit
  const time = t('ui.settings.params.seconds', { seconds })

  return t('ui.settings.control.summary', { objective: OBJECTIVE_LABEL[params.objective].toLowerCase(), time })
}

function SlidersGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <path d="M2 4h7M13 4h1M2 12h1M7 12h7" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      <circle cx="11" cy="4" r="2" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <circle cx="5" cy="12" r="2" fill="none" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  )
}
