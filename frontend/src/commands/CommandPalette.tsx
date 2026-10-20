import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'

import { pushRecent, readRecent } from '../file/project-files'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { runCommand, useCommandList, type Command } from './registry'
import './palette.css'

const RECENT_KEY = 'palette-recent'
const HIDDEN = new Set(['shell.palette'])
const KEY_NAMES: Record<string, string> = { Escape: 'Esc', Space: 'Space' }

export function matchCommands(commands: Command[], query: string, recent: string[]): Command[] {
  const needle = squash(query)
  if (needle === '') {
    const first = recent.flatMap((id) => commands.filter((command) => command.id === id))
    return [...first, ...commands.filter((command) => !recent.includes(command.id))]
  }

  const scored: { command: Command; span: number; start: number }[] = []
  for (const command of commands) {
    const score = fuzzyScore(squash(command.title), needle)
    if (score !== null) {
      scored.push({ command, ...score })
    }
  }
  scored.sort((a, b) => a.span - b.span || a.start - b.start)

  return scored.map((entry) => entry.command)
}

export function runFromPalette(id: string): boolean {
  if (!runCommand(id)) {
    return false
  }

  pushRecent(id, RECENT_KEY)
  return true
}

export function hotkeyLabel(hotkey: string): string {
  return hotkey
    .split('+')
    .map((part) => KEY_NAMES[part] ?? part.replace(/^(Key|Digit)/, ''))
    .join('+')
}

export function CommandPalette() {
  const { dialogs } = useEditor()
  if (dialogs.open?.name !== 'palette') {
    return null
  }

  return <Palette onClose={dialogs.close} />
}

function Palette({ onClose }: { onClose: () => void }) {
  const t = useT()
  const commands = useCommandList()
  const dialog = useRef<HTMLDialogElement>(null)
  const [opener] = useState(() => document.activeElement as HTMLElement | null)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)

  const shown = matchCommands(
    commands.filter((command) => !HIDDEN.has(command.id)),
    query,
    readRecent(RECENT_KEY),
  )
  const current = Math.min(active, shown.length - 1)

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  useEffect(() => {
    document.getElementById(optionId(current))?.scrollIntoView({ block: 'nearest' })
  }, [current])

  const dismiss = () => {
    onClose()
    opener?.focus()
  }

  const run = (command: Command | undefined) => {
    if (!command || command.enabled === false) {
      return
    }
    onClose()
    opener?.focus()
    runFromPalette(command.id)
  }

  const onKeyDown = (event: ReactKeyboardEvent) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.code]
    if (step !== undefined && shown.length > 0) {
      event.preventDefault()
      setActive((current + step + shown.length) % shown.length)
      return
    }
    if (event.code === 'Enter' || event.code === 'NumpadEnter') {
      event.preventDefault()
      run(shown[current])
      return
    }
    if (event.code === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      dismiss()
    }
  }

  return (
    <dialog
      ref={dialog}
      className="cp-box"
      aria-label={t('ui.commands.title')}
      onKeyDown={onKeyDown}
      onCancel={(event) => { event.preventDefault(); dismiss() }}
      onMouseDown={(event) => {
        const { left, right, top, bottom } = event.currentTarget.getBoundingClientRect()
        if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) {
          dismiss()
        }
      }}
    >
      <input
        className="cp-input"
        autoFocus
        role="combobox"
        aria-expanded="true"
        aria-controls="cp-list"
        aria-autocomplete="list"
        aria-activedescendant={current >= 0 ? optionId(current) : undefined}
        aria-label={t('ui.commands.search')}
        placeholder={t('ui.commands.search')}
        value={query}
        onChange={(event) => {
          setQuery(event.target.value)
          setActive(0)
        }}
      />
      <ul id="cp-list" className="cp-list" role="listbox" aria-label={t('ui.commands.list')}>
        {shown.map((command, index) => (
          <li
            key={command.id}
            id={optionId(index)}
            role="option"
            className="cp-option"
            aria-selected={index === current}
            aria-disabled={command.enabled === false}
            onMouseMove={() => setActive(index)}
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => run(command)}
          >
            <span className="cp-title">{command.title}</span>
            {command.hotkey && <kbd>{hotkeyLabel(command.hotkey)}</kbd>}
          </li>
        ))}
      </ul>
      {shown.length === 0 && <p className="cp-none">{t('ui.commands.none')}</p>}
    </dialog>
  )
}

function optionId(index: number): string {
  return `cp-option-${index}`
}

function squash(text: string): string {
  return text.toLocaleLowerCase().replace(/\s+/g, '')
}

function fuzzyScore(title: string, needle: string): { span: number; start: number } | null {
  let best: { span: number; start: number } | null = null
  for (let start = title.indexOf(needle[0]); start !== -1; start = title.indexOf(needle[0], start + 1)) {
    const end = matchEnd(title, needle, start)
    if (end === -1) {
      break
    }
    if (best === null || end - start < best.span) {
      best = { span: end - start, start }
    }
  }

  return best
}

function matchEnd(title: string, needle: string, start: number): number {
  let at = start
  for (const letter of needle.slice(1)) {
    at = title.indexOf(letter, at + 1)
    if (at === -1) {
      return -1
    }
  }

  return at
}
