import { useCommand } from '../commands/registry'
import { FileMenu } from '../file/FileMenu'
import { useT } from '../i18n/I18nProvider'
import { inspectedItem } from '../inspector/inspector-tabs'
import { ContextChip } from './ContextChip'
import { useEditor } from './editor-context'
import { UndoButton } from './UndoButton'
import type { Side } from './usePanelLayout'
import { WorkspaceSwitcher } from './WorkspaceSwitcher'

export function TopBar() {
  const { dialogs } = useEditor()
  const t = useT()
  const paletteTitle = t('ui.shell.palette')
  useCommand({ id: 'shell.palette', title: paletteTitle, hotkey: 'Ctrl+KeyK', run: () => dialogs.openDialog('palette') })

  return (
    <header className="sh-top">
      <div className="sh-top-left">
        <FileMenu />
        <PanelToggle side="left" />
        <ContextChip />
        <UndoButton />
      </div>
      <WorkspaceSwitcher />
      <div className="sh-top-right">
        <button type="button" className="sh-icon" aria-label={paletteTitle} title={`${paletteTitle} (Ctrl+K)`} onClick={() => dialogs.openDialog('palette')}>
          <SearchGlyph />
        </button>
        <PanelToggle side="right" />
      </div>
    </header>
  )
}

function PanelToggle({ side }: { side: Side }) {
  const { panels, selection } = useEditor()
  const t = useT()
  const enabled = side === 'left' || inspectedItem(selection) !== null
  const open = enabled && panels[side].open
  const label = t(`ui.shell.panel.${side}.${open ? 'hide' : 'show'}`)
  const hotkey = side === 'left' ? 'Ctrl+KeyB' : 'Ctrl+Alt+KeyB'
  useCommand({ id: `shell.panel.${side}`, title: t(`ui.shell.panel.${side}.toggle`), hotkey, enabled, run: () => panels.toggle(side) })

  return (
    <button
      type="button"
      className="sh-icon"
      aria-label={label}
      aria-pressed={open}
      disabled={!enabled}
      title={`${label} (${side === 'left' ? 'Ctrl+B' : 'Ctrl+Alt+B'})`}
      onClick={() => panels.toggle(side)}
    >
      <PanelGlyph side={side} />
    </button>
  )
}

function PanelGlyph({ side }: { side: Side }) {
  const x = side === 'left' ? 6 : 10
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <rect x="2" y="2.5" width="12" height="11" rx="1" fill="none" stroke="currentColor" strokeWidth="1.4" />
      <path d={`M${x} 2.5v11`} stroke="currentColor" strokeWidth="1.4" />
    </svg>
  )
}

function SearchGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
      <path d="M10.4 10.4L14 14" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}
