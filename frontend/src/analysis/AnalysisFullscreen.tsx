import { Maximize2, Minimize2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { useAnalysisT } from './i18n'

export function AnalysisFullscreen() {
  const button = useRef<HTMLButtonElement>(null)
  const [maximized, setMaximized] = useState(false)
  const t = useAnalysisT()

  useEffect(() => {
    const control = button.current?.closest('.sh-view')?.querySelector<HTMLButtonElement>(':scope > .sh-view-max')
    if (!control) {
      return
    }
    const sync = () => setMaximized(control.getAttribute('aria-pressed') === 'true')
    const observer = new MutationObserver(sync)
    observer.observe(control, { attributes: true, attributeFilter: ['aria-pressed'] })
    sync()
    return () => observer.disconnect()
  }, [])

  const label = t(maximized ? 'ui.shell.view.restore' : 'ui.shell.view.maximize')
  return <button ref={button} type="button" className="an-fullscreen" aria-label={label} aria-pressed={maximized} title={`${label} (Ctrl+Space)`} onClick={() => button.current?.closest('.sh-view')?.querySelector<HTMLButtonElement>(':scope > .sh-view-max')?.click()}>
    {maximized ? <Minimize2 aria-hidden="true" /> : <Maximize2 aria-hidden="true" />}
  </button>
}
