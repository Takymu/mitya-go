import type { CSSProperties, KeyboardEvent } from 'react'
import { useCommand } from '../commands/registry'
import { formatTime } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { dayRange } from '../sim'
import { useStoredChoice } from '../useStoredChoice'
import { countStatuses, type CursorStates } from './useCursorStates'
import './time-cursor.css'

const HOUR_STEP_MIN = 120
const SHIFT_STEP_MIN = 15
const SHOWN = [true, false] as const
const STEP_KEYS: Record<string, number> = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }
const NO_ENGINEERS: CursorStates['engineers'] = {}

export function TimeCursor() {
  const { at, setAt, plan, scenario, now, cursor } = useEditor()
  const t = useT()
  const [shown, setShown] = useStoredChoice('layout:time-cursor', SHOWN, true)
  const visible = shown || at !== null

  const toggle = () => {
    if (visible && document.activeElement?.closest('.tc-bar')) {
      document.querySelector<HTMLElement>('.leaflet-container')?.focus()
    }
    setShown(!visible)
    setAt(null)
  }
  useCommand({ id: 'time.toggle', title: t('ui.time.toggle'), hotkey: 'KeyT', run: toggle })
  if (!visible || plan === null || scenario === null) {
    return null
  }

  return <TimeBar range={dayRange(scenario, plan.routes)} at={at} now={now} setAt={setAt} cursor={cursor} />
}

interface TimeBarProps {
  range: [number, number]
  at: number | null
  now: number | null
  setAt: (minute: number | null) => void
  cursor: CursorStates | null
}

function TimeBar({ range, at, now, setAt, cursor }: TimeBarProps) {
  const t = useT()
  const [from, to] = range
  const clamp = (minute: number) => Math.min(to, Math.max(from, Math.round(minute)))
  const value = clamp(at ?? now ?? from)
  const share = (minute: number) => ({ '--tc-at': (minute - from) / (to - from) }) as CSSProperties

  const stepByQuarter = (event: KeyboardEvent<HTMLInputElement>) => {
    const direction = STEP_KEYS[event.key]
    if (!event.shiftKey || direction === undefined) {
      return
    }
    event.preventDefault()
    setAt(clamp(value + direction * SHIFT_STEP_MIN))
  }

  return (
    <div className="sim-bar tc-bar">
      <div className="sim-controls">
        <div className={at === null ? 'sim-clock tc-clock is-now' : 'sim-clock tc-clock'}>{formatTime(at ?? value)}</div>
        <div className="tc-track">
          <input
            type="range"
            min={from}
            max={to}
            step={1}
            value={value}
            aria-label={t('ui.time.slider')}
            aria-valuetext={formatTime(value)}
            onChange={(event) => setAt(Number(event.target.value))}
            onKeyDown={stepByQuarter}
          />
          <div className="tc-hours">
            {hourMarks(range).map((minute) => (
              <button key={minute} type="button" className="tc-hour" style={share(minute)} aria-label={t('ui.time.hour', { time: minute })} onClick={() => setAt(minute)}>
                {formatTime(minute)}
              </button>
            ))}
          </div>
        </div>
        <button type="button" className="ghost tc-now" aria-pressed={at === null} onClick={() => setAt(null)}>
          {t('ui.time.now')}
        </button>
      </div>
      <StatusCounts engineers={cursor?.engineers ?? NO_ENGINEERS} at={at} />
    </div>
  )
}

function StatusCounts({ engineers, at }: { engineers: CursorStates['engineers']; at: number | null }) {
  const t = useT()

  return (
    <div className={at === null ? 'tc-counts is-idle' : 'tc-counts'} role="group" aria-label={t('ui.time.statuses', { time: at ?? 0 })}>
      {countStatuses(engineers).map(([status, count]) => {
        const label = t(`ui.time.status.${status}`)
        return (
          <span key={status} className={count === 0 ? `status s-${status} is-zero` : `status s-${status}`} title={`${label} ${count}`}>
            <span className="tc-name">{label} </span>
            <span className="tc-count">{count}</span>
          </span>
        )
      })}
    </div>
  )
}

function hourMarks([from, to]: [number, number]): number[] {
  const marks: number[] = []
  for (let minute = Math.ceil(from / HOUR_STEP_MIN) * HOUR_STEP_MIN; minute <= to; minute += HOUR_STEP_MIN) {
    marks.push(minute)
  }

  return marks
}
