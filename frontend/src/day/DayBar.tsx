import { SimulationBar } from '../components/Simulation'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { hhmm } from '../time'
import { hasFieldEvents, setDayMode, useDayMode, type DayMode } from './day-mode'
import { useEmergencyTool } from './emergency-tool'
import { moveRadio } from './roving'
import { useRealDay } from './use-real-day'
import './day.css'

const MODES: DayMode[] = ['simulation', 'execution']

export function DayBar() {
  const { sim, review, actions, kernel, kernelDay } = useEditor()
  const dayMode = useDayMode(kernel)
  const real = useRealDay()
  const t = useT()
  const mode = kernelDay ? dayMode : 'simulation'
  const executionDisabled = !kernelDay || !hasFieldEvents(kernel)
    ? t('ui.day.field.unavailable')
    : sim.busy ? t('ui.day.alert.rebuilding') : null
  useEmergencyTool(mode === 'simulation')

  const reset = () => {
    review?.decide(false)
    void actions.planDay()
  }
  const switchMode = (next: DayMode) => {
    if (next === 'execution' && sim.playing) {
      sim.toggle()
    } else if (next === 'execution' && sim.resumeIn !== null) {
      sim.setClock(sim.clock)
    }
    setDayMode(next)
  }
  const lead = <ModeSwitch mode={mode} executionDisabled={executionDisabled} onChange={switchMode} />

  return (
    <div className="sim-bar dy-bar">
      {lead}
      {mode === 'execution' ? (
        <div className="sim-controls" role="status">
          {real.state === 'ready' && real.day !== null ? (
            <>
              <span>{t('ui.day.execution.clock')}</span>
              <div className="sim-clock" aria-label={t('ui.day.execution.clock')}>{hhmm(Math.floor(real.day.clock_s / 60))}</div>
              <span>{t('ui.shell.lists.field')}</span>
            </>
          ) : t(real.state === 'error' ? 'ui.day.field.unavailable' : 'ui.day.field.loading')}
        </div>
      ) : <SimulationBar sim={sim} onReset={reset} />}
    </div>
  )
}

function ModeSwitch({ mode, executionDisabled, onChange }: { mode: DayMode; executionDisabled: string | null; onChange: (mode: DayMode) => void }) {
  const t = useT()

  return (
    <div className="seg dy-mode" role="radiogroup" aria-label={t('ui.day.mode.label')}>
      {MODES.map((option) => (
        <button
          key={option}
          type="button"
          role="radio"
          aria-checked={mode === option}
          disabled={option === 'execution' && executionDisabled !== null}
          title={option === 'execution' ? executionDisabled ?? undefined : undefined}
          tabIndex={mode === option ? 0 : -1}
          className={mode === option ? 'on' : ''}
          onClick={() => onChange(option)}
          onKeyDown={(event) => moveRadio(event, executionDisabled === null ? MODES : ['simulation'], mode, onChange)}
        >
          {t(`ui.day.mode.${option}`)}
        </button>
      ))}
    </div>
  )
}
