import { useContext, useRef, useState } from 'react'

import { SimulationBar } from '../components/Simulation'
import { DataContext, useDayView } from '../data/hooks'
import { messageOf } from '../data/store'
import { ContextMenu } from '../shell/ContextMenu'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { hhmm } from '../time'
import { missingFieldRequirement, setDayMode, useDayMode, type DayMode } from './day-mode'
import { useEmergencyTool } from './emergency-tool'
import { FIELD_SIM, GpsImitation } from './GpsImitation'
import { restartDay, setDayClockRunning } from './kernel-commands'
import { moveRadio } from './roving'
import { useRealDay } from './use-real-day'
import './day.css'

const MODES: DayMode[] = ['simulation', 'execution']

export function DayBar() {
  const { sim, review, actions, kernel, kernelDay, kernelDayId, setDay, setWorkspace, dialogs, scenario, selectEngineer, panels } = useEditor()
  const store = useContext(DataContext)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const dayMode = useDayMode(kernel)
  const real = useRealDay()
  const day = useDayView(kernelDay ? kernelDayId : null, null)
  const t = useT()
  const mode = kernelDay ? dayMode : 'simulation'
  const missing = missingFieldRequirement(kernel)
  const simulator = kernel.plugins.some((status) => status.enabled && status.manifest.id === FIELD_SIM)
  const requirement = !kernelDay ? 'plan'
    : missing ?? (sim.busy ? 'busy' : day.state === 'loading' ? 'loading' : day.state !== 'ready' ? 'unavailable' : day.data?.plan === null ? 'plan' : null)
  const executionHint = requirement === null ? null : t(`ui.day.mode.need.${requirement}`)
  const openRequirement = () => {
    if (requirement === 'plan') {
      setWorkspace('planning')
      if (!panels.left.open) panels.toggle('left')
    } else if (requirement === 'field-source' || requirement === 'engineer-link') {
      dialogs.openDialog('settings')
    }
  }
  const showEngineer = () => {
    const id = scenario?.engineers[0]?.id
    if (id) {
      selectEngineer(id)
      if (!panels.right.open) panels.toggle('right')
    }
  }
  useEmergencyTool(mode === 'simulation')

  const reset = async () => {
    if (pending) {
      return
    }
    setPending(true)
    setError(null)
    try {
      if (kernelDayId === null) {
        review?.decide(false)
        await actions.planDay()
        return
      }
      const committed = await restartDay(store.transport, kernelDayId)
      if (committed.day_id !== null) {
        setDay(committed.day_id)
      }
      sim.reset([], sim.range[0], [])
      store.invalidate()
      review?.decide(false)
    } catch (cause) {
      setError(t(messageOf(cause)))
    } finally {
      setPending(false)
    }
  }
  const switchMode = async (next: DayMode) => {
    if (pending || next === mode || kernelDayId === null) {
      return
    }
    setPending(true)
    setError(null)
    sim.pause()
    try {
      await setDayClockRunning(store.transport, kernelDayId, next === 'execution', next === 'execution' ? Math.floor(sim.clock * 60) : undefined)
      store.invalidate()
      setDayMode(next)
    } catch (cause) {
      setError(t(messageOf(cause)))
    } finally {
      setPending(false)
    }
  }
  const lead = <ModeSwitch mode={mode} executionHint={executionHint} actionLabel={requirement === 'plan' ? t('ui.day.mode.open-planning') : requirement === 'field-source' || requirement === 'engineer-link' ? t('ui.day.mode.open-settings') : null} onRequirement={openRequirement} onChange={switchMode} />

  return (
    <div className="sim-bar dy-bar">
      {lead}
      {error !== null && <span role="alert">{error}</span>}
      {mode === 'execution' ? (
        <div className="sim-controls" role="status">
          {real.state === 'ready' && real.day !== null ? (
            <>
              <span>{t('ui.day.execution.clock')}</span>
              <div className="sim-clock" aria-label={t('ui.day.execution.clock')}>{hhmm(Math.floor(real.day.clock_s / 60))}</div>
              <span>{t('ui.shell.lists.field')}</span>
              {scenario?.engineers.length && !Object.values(real.field?.engineers ?? {}).some((engineer) => engineer.last_mark_s !== null || engineer.status !== null) ? (
                <button type="button" className="ghost small" onClick={showEngineer}>{t('ui.day.mode.issue-link')}</button>
              ) : null}
              {simulator && kernelDayId !== null ? <GpsImitation dayId={kernelDayId} /> : null}
            </>
          ) : t(real.state === 'error' ? 'ui.day.field.unavailable' : 'ui.day.field.loading')}
        </div>
      ) : <SimulationBar sim={sim} onReset={reset} />}
    </div>
  )
}

function ModeSwitch({ mode, executionHint, actionLabel, onRequirement, onChange }: { mode: DayMode; executionHint: string | null; actionLabel: string | null; onRequirement: () => void; onChange: (mode: DayMode) => void }) {
  const t = useT()
  const executionButton = useRef<HTMLButtonElement>(null)
  const [hint, setHint] = useState<{ button: HTMLElement; x: number; y: number } | null>(null)
  const choose = (next: DayMode) => {
    if (next === 'execution' && executionHint !== null) {
      const button = executionButton.current
      if (button) {
        const bounds = button.getBoundingClientRect()
        setHint({ button, x: bounds.left, y: bounds.bottom })
      }
      return
    }
    setHint(null)
    onChange(next)
  }

  return (
    <>
      <div className="seg dy-mode" role="radiogroup" aria-label={t('ui.day.mode.label')}>
        {MODES.map((option) => (
          <button
            key={option}
            ref={option === 'execution' ? executionButton : undefined}
            type="button"
            role="radio"
            aria-checked={mode === option}
            aria-describedby={option === 'execution' && hint ? 'day-mode-requirement' : undefined}
            aria-controls={option === 'execution' && hint ? 'day-mode-requirement' : undefined}
            tabIndex={mode === option ? 0 : -1}
            className={mode === option ? 'on' : ''}
            onClick={() => choose(option)}
            onKeyDown={(event) => moveRadio(event, MODES, option, choose)}
          >
            {t(`ui.day.mode.${option}`)}
          </button>
        ))}
      </div>
      {hint && executionHint !== null && (
        <ContextMenu label={t('ui.day.mode.execution')} x={hint.x} y={hint.y} returnFocus={hint.button} onClose={() => setHint(null)}>
          <p id="day-mode-requirement" className="dy-mode-requirement">{executionHint}</p>
          <button type="button" role="menuitem" onClick={actionLabel ? onRequirement : () => setHint(null)}>{actionLabel ?? t('ui.common.close')}</button>
        </ContextMenu>
      )}
    </>
  )
}
