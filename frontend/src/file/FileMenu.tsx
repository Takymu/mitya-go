import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react'

import { hotkeyLabel } from '../commands/CommandPalette'
import { runCommand, useCommand, useCommandList, type Command } from '../commands/registry'
import { defaultName, takeOpenedPlan } from '../components/PlanStorage'
import { formatDate } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { useDismiss } from '../shell/ContextChip'
import { useEditor } from '../shell/editor-context'
import { UndoButton, UndoFeedback } from '../shell/UndoButton'
import { Modal } from '../settings/SettingsDialog'
import type { ScenarioBrief } from '../types'
import { downloadText, newestSavedId, pushRecent, readRecent, routesCsv } from './project-files'
import './file-menu.css'

type Sub = 'recent' | 'export'
type Category = 'file' | 'edit' | 'view' | 'go' | 'help'

interface Saving {
  copy: boolean
  name: string
}

interface Linked {
  day: string
  name: string
  id: string | null
}

const SAVED_MARK_MS = 2000
const MENU_ITEM = '[role="menuitem"]:not(:disabled)'

export function FileMenu() {
  const { actions, dialogs, panels, selection, busy, review, upload, uploading, days, dayId, setDay, plan, scenario, mine, job, kernelDay } = useEditor()
  const t = useT()
  const commands = useCommandList()
  const shortcuts = new Map<string, Command>()
  for (const command of commands) {
    if (command.hotkey === undefined) {
      continue
    }
    const previous = shortcuts.get(command.hotkey)
    if (previous === undefined || previous.enabled === false || command.enabled !== false) {
      shortcuts.set(command.hotkey, command)
    }
  }
  const redoCommand = commands.find((command) => command.id === 'plan.redo')
  const deleteCommand = commands.find((command) => command.id === 'selection.delete')
  const hasSelection = selection.orders.length > 0 || selection.engineers.length > 0
  const navigation = commands.filter((command) => command.id.startsWith('workspace.') || command.id.startsWith('navigation.') || command.id === 'tree.open')
  const [open, setOpen] = useState(false)
  const [category, setCategory] = useState<Category | null>(null)
  const [sub, setSub] = useState<Sub | null>(null)
  const [saving, setSaving] = useState<Saving | null>(null)
  const [linked, setLinked] = useState<Linked | null>(null)
  const [savedMark, setSavedMark] = useState(false)
  const [showShortcuts, setShowShortcuts] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const file = useRef<HTMLInputElement>(null)
  const overwriting = useRef(false)
  const linkedPlan = useRef<string | null>(null)
  const label = t('ui.file.app-menu')

  const locked = review !== null
  const canSave = plan !== null && !busy && !locked
  const canExport = plan !== null && !locked
  const saveTarget = linked?.day === dayId ? linked : null
  const linkedName = saveTarget?.name ?? null
  const recent = locked ? [] : recentDays(days)

  const close = () => {
    setOpen(false)
    setCategory(null)
    setSub(null)
    setSaving(null)
  }
  const box = useDismiss(open, close)

  useEffect(() => {
    if (dayId) {
      pushRecent(dayId)
    }
  }, [dayId])

  useEffect(() => {
    const title = mine?.title
    if (!title || mine.planId === linkedPlan.current) {
      return
    }
    linkedPlan.current = mine.planId
    const item = takeOpenedPlan()
    setLinked({ day: dayId, name: title, id: item?.name === title ? item.id : null })
  }, [mine?.planId, mine?.title])

  useEffect(() => {
    if (job?.kind === 'plan') {
      setLinked(null)
    }
  }, [job?.kind])

  useEffect(() => {
    if (!savedMark) {
      return
    }
    const timer = window.setTimeout(() => setSavedMark(false), SAVED_MARK_MS)
    return () => window.clearTimeout(timer)
  }, [savedMark])

  const pick = (run: () => void) => {
    close()
    trigger.current?.focus()
    run()
  }

  const pickFile = () => file.current?.click()
  const openProjects = () => dialogs.openDialog('projects')
  const openSettings = () => dialogs.openDialog('settings')
  const startSave = (copy: boolean) => {
    const name = copy && linkedName ? t('ui.file.copy-name', { name: linkedName }) : (linkedName ?? defaultName())
    setSub(null)
    setSaving({ copy, name })
    setOpen(true)
  }

  const link = async (name: string, savedId?: string | void) => {
    if (savedId !== undefined) {
      setLinked({ day: dayId, name, id: savedId })
      return
    }
    const items = await actions.listSaved().catch(() => [])
    setLinked({ day: dayId, name, id: newestSavedId(items, name) })
  }

  const commitSave = async (name: string, copy: boolean) => {
    const savedId = await (copy ? actions.saveCopy(name) : actions.save(name))
    close()
    trigger.current?.focus()
    await link(name, savedId)
  }

  const overwrite = async (target: Linked) => {
    if (overwriting.current) {
      return
    }
    overwriting.current = true
    try {
      const savedId = await actions.save(target.name)
      if (target.id && !kernelDay) {
        await actions.removeSaved(target.id)
      }
      setSavedMark(true)
      await link(target.name, savedId)
    } finally {
      overwriting.current = false
    }
  }

  const save = () => {
    if (!canSave) {
      return
    }
    if (saveTarget === null) {
      startSave(false)
      return
    }
    close()
    void overwrite(saveTarget).catch(() => undefined)
  }

  const saveCopy = () => {
    if (canSave) {
      startSave(true)
    }
  }

  const exportReport = () => {
    void actions.exportReport()
  }

  const exportCsv = () => {
    if (plan && scenario) {
      downloadText(t('ui.file.csv.file', { name: scenario.name, date: scenario.date }), routesCsv(plan, scenario), 'text/csv;charset=utf-8')
    }
  }

  useCommand({ id: 'file.new', title: t('ui.file.new'), enabled: !busy && !uploading, run: pickFile })
  useCommand({ id: 'file.open', title: t('ui.file.command.open'), hotkey: 'Ctrl+KeyO', enabled: !locked, run: openProjects })
  useCommand({ id: 'file.save', title: t('ui.file.save'), hotkey: 'Ctrl+KeyS', enabled: canSave, run: save })
  useCommand({ id: 'file.save-copy', title: t('ui.file.command.save-copy'), hotkey: 'Ctrl+Shift+KeyS', enabled: canSave, run: saveCopy })
  useCommand({ id: 'file.export-json', title: t('ui.file.command.export-json'), enabled: canExport, run: exportReport })
  useCommand({ id: 'file.export-csv', title: t('ui.file.command.export-csv'), enabled: canExport && scenario !== null, run: exportCsv })
  useCommand({ id: 'file.settings', title: t('ui.file.settings'), run: openSettings })
  useCommand({ id: 'shell.panel.bottom', title: t('ui.shell.lists.label'), run: () => panels.toggle('bottom') })
  useCommand({ id: 'edit.find', title: t('ui.file.find'), hotkey: 'Ctrl+KeyF', run: () => runCommand('shell.palette') })
  useCommand({ id: 'edit.redo', title: t('ui.file.redo'), hotkey: 'Ctrl+KeyY', enabled: redoCommand !== undefined && redoCommand.enabled !== false, run: () => runCommand('plan.redo') })
  useCommand({ id: 'edit.redo-alternate', title: t('ui.file.redo'), hotkey: 'Ctrl+Shift+KeyZ', enabled: redoCommand !== undefined && redoCommand.enabled !== false, run: () => runCommand('plan.redo') })
  useBrowserKeyGuard('KeyS', !canSave)
  useBrowserKeyGuard('KeyO', locked)

  const onKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.code === 'Tab' && !saving) {
      trigger.current?.focus()
      close()
      return
    }
    if (event.code !== 'Escape' || !open) {
      return
    }
    event.preventDefault()
    event.stopPropagation()
    close()
    trigger.current?.focus()
  }

  const hoverPlain = { onMouseEnter: () => setSub(null) }
  const commandItem = (id: string, title?: string, shortcut?: string) => {
    const command = commands.find((entry) => entry.id === id)
    return <CommandItem key={id} command={command} title={title} shortcut={shortcut} onPick={() => pick(() => runCommand(id))} />
  }
  const categoryProps = (name: Category) => ({
    label: t(`ui.file.category.${name}`),
    open: category === name,
    disabled: false,
    onOpen: () => { setCategory(name); setSub(null) },
    onClose: () => { setCategory(null); setSub(null) },
  })

  return (
    <div className="fm-box" ref={box} onKeyDown={onKeyDown}>
      <button
        ref={trigger}
        type="button"
        className="sh-icon"
        aria-label={label}
        title={label}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => (open ? close() : setOpen(true))}
      >
        <MenuGlyph />
      </button>
      <UndoFeedback />
      <span className="fm-saved" role="status">
        {savedMark ? t('ui.file.saved') : ''}
      </span>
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
      {open && saving && (
        <SaveField
          title={t(saving.copy ? 'ui.file.save-copy' : 'ui.file.save')}
          initial={saving.name}
          onSave={(name) => commitSave(name, saving.copy)}
          onCancel={() => {
            close()
            trigger.current?.focus()
          }}
        />
      )}
      {open && !saving && (
        <Menu className="sh-pop fm-menu fm-root" label={label} focusFirst>
          <SubMenu {...categoryProps('file')}>
            <button type="button" role="menuitem" tabIndex={-1} {...hoverPlain} disabled={busy || Boolean(uploading)} onClick={() => pick(() => runCommand('file.new'))}>
              {t('ui.file.new')}
            </button>
            <button type="button" role="menuitem" tabIndex={-1} {...hoverPlain} disabled={locked} onClick={() => pick(() => runCommand('file.open'))}>
              {t('ui.file.open')}
              <kbd>Ctrl+O</kbd>
            </button>
            <SubMenu label={t('ui.file.recent')} open={sub === 'recent'} disabled={recent.length === 0} onOpen={() => setSub('recent')} onClose={() => setSub(null)}>
              {recent.map((day) => (
                <button key={day.id} type="button" role="menuitem" tabIndex={-1} aria-current={day.id === dayId} disabled={busy} onClick={() => pick(() => setDay(day.id))}>
                  <span className="fm-name">{day.name}</span>
                  <span className="fm-hint">{formatDate(day.date)}</span>
                </button>
              ))}
            </SubMenu>
            <hr />
            <button type="button" role="menuitem" tabIndex={-1} {...hoverPlain} disabled={!canSave} onClick={() => pick(() => runCommand('file.save'))}>
              {t('ui.file.save')}
              <kbd>Ctrl+S</kbd>
            </button>
            <button type="button" role="menuitem" tabIndex={-1} {...hoverPlain} disabled={!canSave} onClick={() => pick(() => runCommand('file.save-copy'))}>
              {t('ui.file.save-copy')}
              <kbd>Ctrl+Shift+S</kbd>
            </button>
            <hr />
            <SubMenu label={t('ui.file.export')} open={sub === 'export'} disabled={!canExport} onOpen={() => setSub('export')} onClose={() => setSub(null)}>
              <button type="button" role="menuitem" tabIndex={-1} onClick={() => pick(() => runCommand('file.export-json'))}>
                {t('ui.file.export.json')}
                <span className="fm-hint">JSON</span>
              </button>
              <button type="button" role="menuitem" tabIndex={-1} disabled={scenario === null} onClick={() => pick(() => runCommand('file.export-csv'))}>
                {t('ui.file.export.csv')}
                <span className="fm-hint">CSV</span>
              </button>
            </SubMenu>
            <hr />
            <button type="button" role="menuitem" tabIndex={-1} {...hoverPlain} onClick={() => pick(() => runCommand('file.settings'))}>
              {t('ui.file.settings')}
            </button>
          </SubMenu>
          <SubMenu {...categoryProps('edit')}>
            <UndoButton onUndo={() => pick(() => runCommand('plan.undo'))} />
            {commandItem('plan.redo', t('ui.file.redo'), 'Ctrl+Y / Ctrl+Shift+Z')}
            <button type="button" role="menuitem" tabIndex={-1} disabled={!hasSelection || deleteCommand === undefined || deleteCommand.enabled === false} onClick={() => pick(() => runCommand('selection.delete'))}>
              {t('ui.file.delete')}
              <kbd>Delete</kbd>
            </button>
            <hr />
            {commandItem('edit.find', t('ui.file.find'), 'Ctrl+F')}
          </SubMenu>
          <SubMenu {...categoryProps('view')}>
            {['planning', 'day', 'analysis'].map((workspace) => commandItem(`workspace.${workspace}`, t(`ui.shell.workspace.${workspace}`)))}
            <hr />
            {commandItem('shell.panel.left', t('ui.shell.panel.left.toggle'))}
            {commandItem('shell.panel.right', t('ui.shell.panel.right.toggle'))}
            {commandItem('shell.panel.bottom', t('ui.shell.lists.label'))}
            <hr />
            {commandItem('settings.theme', t('ui.settings.command.theme'))}
            {commandItem('settings.lang', t('ui.settings.command.lang'))}
          </SubMenu>
          <SubMenu {...categoryProps('go')}>
            {commandItem('shell.palette')}
            <hr />
            {navigation.map((command) => commandItem(command.id))}
          </SubMenu>
          <SubMenu {...categoryProps('help')}>
            <button type="button" role="menuitem" tabIndex={-1} onClick={() => pick(() => setShowShortcuts(true))}>
              {t('ui.file.shortcuts')}
            </button>
          </SubMenu>
        </Menu>
      )}
      {showShortcuts && (
        <Modal title={t('ui.file.shortcuts')} className="fm-shortcuts-dialog" onClose={() => setShowShortcuts(false)}>
          <div className="fm-shortcuts">
            {[...shortcuts].map(([hotkey, command]) => (
              <div className="fm-shortcut" key={hotkey}>
                <span>{command.title}</span>
                <kbd>{hotkeyLabel(hotkey)}</kbd>
              </div>
            ))}
          </div>
        </Modal>
      )}
    </div>
  )
}

function recentDays(days: ScenarioBrief[]): ScenarioBrief[] {
  return readRecent()
    .map((id) => days.find((day) => day.id === id))
    .filter((day): day is ScenarioBrief => day !== undefined)
}

function useBrowserKeyGuard(code: string, blocked: boolean) {
  useEffect(() => {
    if (!blocked) {
      return
    }
    const guard = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.code === code) {
        event.preventDefault()
      }
    }

    window.addEventListener('keydown', guard)
    return () => window.removeEventListener('keydown', guard)
  }, [code, blocked])
}

interface CommandItemProps {
  command: Command | undefined
  title?: string
  shortcut?: string
  onPick: () => void
}

function CommandItem({ command, title, shortcut, onPick }: CommandItemProps) {
  const hotkey = shortcut ?? (command?.hotkey ? hotkeyLabel(command.hotkey) : undefined)
  return (
    <button type="button" role="menuitem" tabIndex={-1} disabled={command === undefined || command.enabled === false} onClick={onPick}>
      <span className="fm-name">{title ?? command?.title}</span>
      {hotkey && <kbd>{hotkey}</kbd>}
    </button>
  )
}

interface MenuProps {
  className: string
  label: string
  focusFirst: boolean
  onLeave?: () => void
  children: ReactNode
}

function Menu({ className, label, focusFirst, onLeave, children }: MenuProps) {
  const menu = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (focusFirst) {
      menu.current?.querySelector<HTMLElement>(MENU_ITEM)?.focus()
    }
  }, [focusFirst])

  const onKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if ((event.code === 'ArrowLeft' || event.code === 'Escape') && onLeave) {
      event.preventDefault()
      event.stopPropagation()
      onLeave()
      return
    }
    if (!menu.current) {
      return
    }
    const items = ownItems(menu.current)
    if (event.code === 'Home' || event.code === 'End') {
      event.preventDefault()
      event.stopPropagation()
      items[event.code === 'Home' ? 0 : items.length - 1]?.focus()
      return
    }
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.code]
    if (step === undefined) {
      if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && event.key !== ' ') {
        event.stopPropagation()
        const index = items.indexOf(document.activeElement as HTMLElement)
        const ordered = [...items.slice(index + 1), ...items.slice(0, index + 1)]
        ordered.find((item) => item.textContent?.trim().toLocaleLowerCase().startsWith(event.key.toLocaleLowerCase()))?.focus()
      }
      return
    }
    event.preventDefault()
    event.stopPropagation()

    const index = items.indexOf(document.activeElement as HTMLElement)
    items[(index + step + items.length) % items.length]?.focus()
  }

  return (
    <div ref={menu} className={className} role="menu" aria-label={label} onKeyDown={onKeyDown}>
      {children}
    </div>
  )
}

function ownItems(menu: HTMLElement): HTMLElement[] {
  return [...menu.querySelectorAll<HTMLElement>(MENU_ITEM)].filter((item) => item.closest('[role="menu"]') === menu)
}

interface SubMenuProps {
  label: string
  open: boolean
  disabled: boolean
  onOpen: () => void
  onClose: () => void
  children: ReactNode
}

function SubMenu({ label, open, disabled, onOpen, onClose, children }: SubMenuProps) {
  const button = useRef<HTMLButtonElement>(null)
  const [byKey, setByKey] = useState(false)

  const openByKey = (event: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (event.code !== 'ArrowRight' && event.code !== 'Enter' && event.code !== 'Space') {
      return
    }
    event.preventDefault()
    event.stopPropagation()
    setByKey(true)
    onOpen()
  }

  const openByMouse = () => {
    setByKey(false)
    onOpen()
  }

  const leave = () => {
    onClose()
    button.current?.focus()
  }

  return (
    <div className="fm-sub" onMouseEnter={disabled ? undefined : openByMouse}>
      <button
        ref={button}
        type="button"
        role="menuitem"
        tabIndex={-1}
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={disabled}
        onClick={(event) => {
          setByKey(event.detail === 0)
          onOpen()
        }}
        onKeyDown={openByKey}
      >
        {label}
        <ChevronGlyph />
      </button>
      {open && (
        <Menu className="fm-menu fm-flyout" label={label} focusFirst={byKey} onLeave={leave}>
          {children}
        </Menu>
      )}
    </div>
  )
}

interface SaveFieldProps {
  title: string
  initial: string
  onSave: (name: string) => Promise<void>
  onCancel: () => void
}

function SaveField({ title, initial, onSave, onCancel }: SaveFieldProps) {
  const t = useT()
  const [name, setName] = useState(initial)
  const [busy, setBusy] = useState(false)
  const trimmed = name.trim()

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!trimmed || busy) {
      return
    }
    setBusy(true)
    try {
      await onSave(trimmed)
    } catch {
      setBusy(false)
    }
  }

  return (
    <form className="sh-pop fm-menu fm-save" role="dialog" aria-labelledby="fm-save-title" onSubmit={(event) => void submit(event)}>
      <span id="fm-save-title" className="fm-save-title">
        {title}
      </span>
      <input
        autoFocus
        value={name}
        maxLength={80}
        aria-label={t('ui.file.name')}
        onChange={(event) => setName(event.target.value)}
        onFocus={(event) => event.target.select()}
      />
      <div className="fm-save-actions">
        <button type="button" className="ghost small" onClick={onCancel}>
          {t('ui.common.cancel')}
        </button>
        <button type="submit" className="primary small" disabled={busy || !trimmed}>
          {t('ui.common.save')}
        </button>
      </div>
    </form>
  )
}

function MenuGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <path d="M2.5 4h11M2.5 8h11M2.5 12h11" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}

function ChevronGlyph() {
  return (
    <svg className="glyph fm-chevron" viewBox="0 0 16 16" aria-hidden>
      <path d="M6.5 4.5L10 8l-3.5 3.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}
