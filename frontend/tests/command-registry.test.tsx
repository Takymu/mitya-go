import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderToString } from 'react-dom/server'
import { registerCommand, runCommand, useCommandList, type Command } from '../src/commands/registry'
import { registerTool, SELECT_TOOL, setActiveTool, useActiveTool, type Tool } from '../src/tools/registry'

interface Press {
  code: string
  key: string
  ctrlKey?: boolean
  metaKey?: boolean
  shiftKey?: boolean
  target?: { tagName: string; type?: string; isContentEditable?: boolean }
}

const cleanups: (() => void)[] = []

function register(command: Command): () => void {
  const unregister = registerCommand(command)
  cleanups.push(unregister)
  return unregister
}

function press({ code, key, ctrlKey = false, metaKey = false, shiftKey = false, target = { tagName: 'BODY' } }: Press): Event {
  const event = new Event('keydown', { cancelable: true })
  Object.defineProperties(event, {
    code: { value: code },
    key: { value: key },
    ctrlKey: { value: ctrlKey },
    metaKey: { value: metaKey },
    altKey: { value: false },
    shiftKey: { value: shiftKey },
    target: { value: target },
  })
  window.dispatchEvent(event)
  return event
}

beforeEach(() => {
  vi.stubGlobal('window', new EventTarget())
})

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) {
    cleanup()
  }
  vi.unstubAllGlobals()
})

describe('command hotkeys', () => {
  it('match the physical key, so Ctrl+Z works with the Russian layout', () => {
    const undo = vi.fn()
    register({ id: 'file.undo', title: 'Отменить', hotkey: 'Ctrl+KeyZ', run: undo })

    const event = press({ code: 'KeyZ', key: 'я', ctrlKey: true })
    press({ code: 'KeyZ', key: 'я' })
    press({ code: 'KeyZ', key: 'Я', ctrlKey: true, shiftKey: true })

    expect(undo).toHaveBeenCalledTimes(1)
    expect(event.defaultPrevented).toBe(true)
  })

  it('ignore a single letter typed in a text field but keep Esc and Ctrl shortcuts', () => {
    const move = vi.fn()
    const save = vi.fn()
    const close = vi.fn()
    register({ id: 'tool.move', title: 'Перенос', hotkey: 'KeyM', run: move })
    register({ id: 'file.save', title: 'Сохранить', hotkey: 'Ctrl+KeyS', run: save })
    register({ id: 'dialog.close', title: 'Закрыть', hotkey: 'Escape', run: close })
    const field = { tagName: 'INPUT', type: 'text' }

    press({ code: 'KeyM', key: 'ь', target: field })
    press({ code: 'KeyM', key: 'ь', target: { tagName: 'TEXTAREA' } })
    press({ code: 'KeyM', key: 'ь', target: { tagName: 'DIV', isContentEditable: true } })
    press({ code: 'KeyS', key: 'ы', ctrlKey: true, target: field })
    press({ code: 'Escape', key: 'Escape', target: field })
    press({ code: 'KeyM', key: 'ь', target: { tagName: 'INPUT', type: 'range' } })

    expect(move).toHaveBeenCalledTimes(1)
    expect(save).toHaveBeenCalledTimes(1)
    expect(close).toHaveBeenCalledTimes(1)
  })

  it('ctrl z in a text field does not run plan undo', () => {
    const undo = vi.fn()
    register({ id: 'plan.undo', title: 'Отменить перенос', hotkey: 'Ctrl+KeyZ', run: undo })
    const fields = [
      { tagName: 'INPUT', type: 'text' },
      { tagName: 'TEXTAREA' },
      { tagName: 'SELECT' },
      { tagName: 'DIV', isContentEditable: true },
    ]

    const events = fields.flatMap((target) => [
      press({ code: 'KeyZ', key: 'я', ctrlKey: true, target }),
      press({ code: 'KeyZ', key: 'z', metaKey: true, target }),
    ])
    const plain = press({ code: 'KeyZ', key: 'z', metaKey: true })

    expect(undo).toHaveBeenCalledTimes(1)
    expect(events.every((event) => !event.defaultPrevented)).toBe(true)
    expect(plain.defaultPrevented).toBe(true)
  })

  it('leave every text editing shortcut to the browser inside a text field', () => {
    const undo = vi.fn()
    for (const code of ['KeyA', 'KeyC', 'KeyV', 'KeyX', 'KeyY', 'KeyZ']) {
      register({ id: `file.${code}`, title: code, hotkey: `Ctrl+${code}`, run: undo })
    }
    const field = { tagName: 'INPUT', type: 'search' }

    const events = ['KeyA', 'KeyC', 'KeyV', 'KeyX', 'KeyY', 'KeyZ'].flatMap((code) => [
      press({ code, key: code.slice(-1).toLowerCase(), ctrlKey: true, target: field }),
      press({ code, key: code.slice(-1), metaKey: true, target: field }),
    ])

    expect(undo).not.toHaveBeenCalled()
    expect(events.every((event) => !event.defaultPrevented)).toBe(true)
  })

  it('keep Esc and other Ctrl or Cmd shortcuts inside every text field', () => {
    const close = vi.fn()
    const save = vi.fn()
    register({ id: 'dialog.close', title: 'Закрыть', hotkey: 'Escape', run: close })
    register({ id: 'file.save', title: 'Сохранить', hotkey: 'Ctrl+KeyS', run: save })
    const fields = [
      { tagName: 'INPUT', type: 'text' },
      { tagName: 'TEXTAREA' },
      { tagName: 'SELECT' },
      { tagName: 'DIV', isContentEditable: true },
    ]

    for (const target of fields) {
      press({ code: 'Escape', key: 'Escape', target })
      press({ code: 'KeyS', key: 'ы', ctrlKey: true, target })
      press({ code: 'KeyS', key: 's', metaKey: true, target })
    }

    expect(close).toHaveBeenCalledTimes(fields.length)
    expect(save).toHaveBeenCalledTimes(fields.length * 2)
  })

  it('give the key to the command registered last', () => {
    const select = vi.fn()
    const close = vi.fn()
    register({ id: 'tool.reset', title: 'Выделение', hotkey: 'Escape', run: select })
    register({ id: 'dialog.close', title: 'Закрыть', hotkey: 'Escape', run: close })

    press({ code: 'Escape', key: 'Escape' })

    expect(close).toHaveBeenCalledTimes(1)
    expect(select).not.toHaveBeenCalled()
  })

  it('do not run a command after it is unregistered or while it is disabled', () => {
    const undo = vi.fn()
    const save = vi.fn()
    const unregister = register({ id: 'file.undo', title: 'Отменить', hotkey: 'Ctrl+KeyZ', run: undo })
    register({ id: 'file.save', title: 'Сохранить', hotkey: 'Ctrl+KeyS', run: save, enabled: false })

    unregister()
    const event = press({ code: 'KeyZ', key: 'z', ctrlKey: true })
    press({ code: 'KeyS', key: 's', ctrlKey: true })

    expect(undo).not.toHaveBeenCalled()
    expect(save).not.toHaveBeenCalled()
    expect(event.defaultPrevented).toBe(false)
    expect(runCommand('file.undo')).toBe(false)
    expect(runCommand('file.save')).toBe(false)
  })
})

describe('command list', () => {
  it('keeps the earlier command when a later one with the same id goes away', () => {
    const first = vi.fn()
    const second = vi.fn()
    register({ id: 'file.save', title: 'Сохранить', run: first })
    const unregisterSecond = register({ id: 'file.save', title: 'Сохранить', run: second })

    runCommand('file.save')
    unregisterSecond()
    runCommand('file.save')

    expect(second).toHaveBeenCalledTimes(1)
    expect(first).toHaveBeenCalledTimes(1)
  })

  it('runs a command by id with an argument', () => {
    const open = vi.fn()
    register({ id: 'workspace.open', title: 'Открыть пространство', run: open })

    expect(runCommand('workspace.open', 'day')).toBe(true)
    expect(open).toHaveBeenCalledWith('day')
  })

  it('lists the registered commands for the command search', () => {
    register({ id: 'file.save', title: 'Сохранить', hotkey: 'Ctrl+KeyS', run: () => undefined })
    register({ id: 'workspace.day', title: 'День', hotkey: 'Digit2', run: () => undefined })
    const Titles = () => <>{useCommandList().map((command) => `${command.title}:${command.hotkey}`).join(' | ')}</>

    expect(renderToString(<Titles />)).toBe('Сохранить:Ctrl+KeyS | День:Digit2')
  })
})

describe('active tool', () => {
  const select: Tool = { id: SELECT_TOOL, icon: 'V', title: 'Выделение', hotkey: 'KeyV', workspaces: ['planning', 'day'], cursor: 'default' }
  const move: Tool = { id: 'move', icon: 'M', title: 'Перенос', hotkey: 'KeyM', workspaces: ['planning'], cursor: 'grab' }
  const Active = () => <>{useActiveTool()?.id ?? 'none'}</>

  it('goes back to the select tool on Esc', () => {
    cleanups.push(registerTool(select), registerTool(move))

    setActiveTool('move')
    const before = renderToString(<Active />)
    press({ code: 'Escape', key: 'Escape' })

    expect(before).toBe('move')
    expect(renderToString(<Active />)).toBe(SELECT_TOOL)
  })

  it('goes back to the select tool when the active tool is unregistered', () => {
    const unregister = registerTool(move)
    cleanups.push(registerTool(select))

    setActiveTool('move')
    unregister()

    expect(renderToString(<Active />)).toBe(SELECT_TOOL)
  })
})
