import { useRef, useState } from 'react'

import { useT } from '../i18n/I18nProvider'
import { useDismiss } from '../shell/ContextChip'
import { useEditor } from '../shell/editor-context'
import './file-menu.css'

export function FileMenu() {
  const { actions, dialogs, canUndo, busy, review, upload } = useEditor()
  const t = useT()
  const [open, setOpen] = useState(false)
  const box = useDismiss(open, () => setOpen(false))
  const file = useRef<HTMLInputElement>(null)
  const exportUrl = review ? null : actions.exportUrl('json')
  const label = t('ui.shell.file.menu')

  const pick = (run: () => void) => {
    setOpen(false)
    run()
  }

  return (
    <div className="fm-box" ref={box}>
      <button type="button" className="sh-icon" aria-label={label} title={label} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
        <MenuGlyph />
      </button>
      <input
        ref={file}
        type="file"
        accept=".csv,.json"
        hidden
        onChange={(event) => {
          const picked = event.target.files?.[0]
          event.target.value = ''
          if (picked) {
            upload(picked)
          }
        }}
      />
      {open && (
        <div className="sh-pop fm-menu" role="menu">
          <button type="button" role="menuitem" disabled={busy} onClick={() => pick(() => file.current?.click())}>
            {t('ui.shell.file.upload')}
          </button>
          <button type="button" role="menuitem" disabled={!canUndo || busy} onClick={() => pick(() => void actions.undo())}>
            {t('ui.shell.file.undo')}
            <kbd>Ctrl+Z</kbd>
          </button>
          {exportUrl ? (
            <a role="menuitem" href={exportUrl} target="_blank" rel="noreferrer" onClick={() => setOpen(false)}>
              {t('ui.shell.file.export')}
            </a>
          ) : (
            <button type="button" role="menuitem" disabled>
              {t('ui.shell.file.export')}
            </button>
          )}
          <hr />
          <button type="button" role="menuitem" onClick={() => pick(() => dialogs.openDialog('settings'))}>
            {t('ui.shell.file.settings')}
          </button>
        </div>
      )}
    </div>
  )
}

function MenuGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <path d="M2.5 4h11M2.5 8h11M2.5 12h11" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}
