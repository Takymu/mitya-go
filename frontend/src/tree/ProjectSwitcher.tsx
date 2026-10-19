import { useEditor } from '../shell/editor-context'
import './tree.css'

export function ProjectSwitcher({ onClose }: { onClose: () => void }) {
  const { days, dayId, setDay, busy } = useEditor()

  return (
    <ul className="tr-switch" role="menu">
      {days.map((day) => (
        <li key={day.id} role="none">
          <button
            type="button"
            role="menuitemradio"
            aria-checked={day.id === dayId}
            disabled={busy}
            onClick={() => {
              setDay(day.id)
              onClose()
            }}
          >
            {day.name}
          </button>
        </li>
      ))}
    </ul>
  )
}
