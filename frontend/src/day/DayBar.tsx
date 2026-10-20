import { SimulationBar } from '../components/Simulation'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { hasFieldEvents, setDayMode, useDayMode, type DayMode } from './day-mode'
import { useEmergencyTool } from './emergency-tool'
import { moveRadio } from './roving'
import './day.css'

const MODES: DayMode[] = ['simulation', 'execution']

export function DayBar() {
  const { sim, review, actions, kernel, kernelDay } = useEditor()
  const dayMode = useDayMode(kernel)
  const mode = kernelDay ? dayMode : 'simulation'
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
  const lead = kernelDay && hasFieldEvents(kernel) ? <ModeSwitch mode={mode} onChange={switchMode} /> : null

  if (mode === 'execution') {
    return <div className="sim-bar">{lead}</div>
  }
  return <SimulationBar sim={sim} onReset={reset} lead={lead} />
}

function ModeSwitch({ mode, onChange }: { mode: DayMode; onChange: (mode: DayMode) => void }) {
  const t = useT()

  return (
    <div className="seg dy-mode" role="radiogroup" aria-label={t('ui.day.mode.label')}>
      {MODES.map((option) => (
        <button
          key={option}
          type="button"
          role="radio"
          aria-checked={mode === option}
          tabIndex={mode === option ? 0 : -1}
          className={mode === option ? 'on' : ''}
          onClick={() => onChange(option)}
          onKeyDown={(event) => moveRadio(event, MODES, mode, onChange)}
        >
          {t(`ui.day.mode.${option}`)}
        </button>
      ))}
    </div>
  )
}
