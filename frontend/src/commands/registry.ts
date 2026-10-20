import { useEffect, useRef, useSyncExternalStore } from 'react'

export interface Command {
  id: string
  title: string
  hotkey?: string
  run: (arg?: unknown) => void
  enabled?: boolean
  available?: (arg?: unknown) => boolean
}

const NON_TEXT_INPUTS = new Set(['button', 'checkbox', 'color', 'file', 'image', 'radio', 'range', 'reset', 'submit'])
const TEXT_EDITING_CODES = new Set(['KeyA', 'KeyC', 'KeyV', 'KeyX', 'KeyY', 'KeyZ'])

const listeners = new Set<() => void>()
let registered: Command[] = []
let snapshot: Command[] = []
let keyTarget: Window | null = null

export function registerCommand(command: Command): () => void {
  registered = [...registered, command]
  changed()

  return () => {
    if (!registered.includes(command)) {
      return
    }
    registered = registered.filter((entry) => entry !== command)
    changed()
  }
}

export function useCommand(command: Command): void {
  const latest = useRef(command)
  const { id, title, hotkey, enabled } = command

  useEffect(() => {
    latest.current = command
  })

  useEffect(
    () => registerCommand({ id, title, hotkey, enabled, available: (arg) => latest.current.available?.(arg) ?? true, run: (arg) => latest.current.run(arg) }),
    [id, title, hotkey, enabled],
  )
}

export function useCommandList(): Command[] {
  return useSyncExternalStore(subscribe, currentCommands, currentCommands)
}

export function runCommand(id: string, arg?: unknown): boolean {
  const command = snapshot.find((candidate) => candidate.id === id)
  if (command === undefined || command.enabled === false || command.available?.(arg) === false) {
    return false
  }

  command.run(arg)
  return true
}

function changed() {
  snapshot = registered.filter((entry, index) => !registered.slice(index + 1).some((later) => later.id === entry.id))
  for (const listener of listeners) {
    listener()
  }
  listenToKeys()
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function currentCommands(): Command[] {
  return snapshot
}

function listenToKeys() {
  if (registered.length > 0 && keyTarget === null && typeof window !== 'undefined') {
    keyTarget = window
    keyTarget.addEventListener('keydown', onKeyDown)
  }
  if (registered.length === 0 && keyTarget !== null) {
    keyTarget.removeEventListener('keydown', onKeyDown)
    keyTarget = null
  }
}

function onKeyDown(event: KeyboardEvent) {
  const withCtrl = event.ctrlKey || event.metaKey
  const inField = isTextField(event.target)
  if (event.defaultPrevented) {
    return
  }
  if (inField && !withCtrl && event.code !== 'Escape') {
    return
  }
  if (inField && withCtrl && TEXT_EDITING_CODES.has(event.code)) {
    return
  }

  const command = [...snapshot].reverse().find((candidate) => candidate.enabled !== false && matches(candidate.hotkey, event))
  if (command === undefined) {
    return
  }

  event.preventDefault()
  command.run()
}

function matches(hotkey: string | undefined, event: KeyboardEvent): boolean {
  if (hotkey === undefined) {
    return false
  }
  const modifiers = hotkey.split('+')
  const code = modifiers.pop()

  return (
    event.code === code &&
    modifiers.includes('Ctrl') === (event.ctrlKey || event.metaKey) &&
    modifiers.includes('Alt') === event.altKey &&
    modifiers.includes('Shift') === event.shiftKey
  )
}

function isTextField(target: EventTarget | null): boolean {
  const element = target as { tagName?: string; type?: string; isContentEditable?: boolean } | null
  if (element?.isContentEditable) {
    return true
  }
  if (element?.tagName === 'TEXTAREA' || element?.tagName === 'SELECT') {
    return true
  }

  return element?.tagName === 'INPUT' && !NON_TEXT_INPUTS.has(element.type ?? 'text')
}
