import { afterEach, describe, expect, it, vi } from 'vitest'

import { hotkeyLabel, matchCommands, runFromPalette } from '../src/commands/CommandPalette'
import { registerCommand, type Command } from '../src/commands/registry'
import { setLang, tr } from '../src/i18n/i18n'

const cleanups: (() => void)[] = []

function command(id: string, title: string, extra: Partial<Command> = {}): Command {
  return { id, title, run: () => undefined, ...extra }
}

function titles(commands: Command[]): string[] {
  return commands.map((entry) => entry.title)
}

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) {
    cleanup()
  }
  setLang('ru')
})

describe('matchCommands', () => {
  const list = [command('workspace.planning', 'Планирование'), command('tree.plan', '+ план'), command('file.save', 'Сохранить план')]

  it('finds a title by letters in order, so "плн" finds "+ план"', () => {
    expect(titles(matchCommands(list, 'плн', []))).toContain('+ план')
    expect(titles(matchCommands(list, 'нлп', []))).toEqual([])
  })

  it('puts the tighter and earlier match first and ignores case and spaces', () => {
    expect(titles(matchCommands(list, 'П Л А Н', []))).toEqual(['Планирование', '+ план', 'Сохранить план'])
    expect(titles(matchCommands(list, 'спл', []))).toEqual(['Сохранить план'])
  })

  it('shows recent commands first when the query is empty', () => {
    expect(titles(matchCommands(list, '', ['file.save', 'gone']))).toEqual(['Сохранить план', 'Планирование', '+ план'])
  })

  it('searches the titles in the current language', () => {
    setLang('en')
    const english = [command('file.save', tr('ui.file.save')), command('file.open', tr('ui.file.command.open'))]

    expect(titles(matchCommands(english, 'save', []))).toEqual(['Save plan'])
  })
})

describe('runFromPalette', () => {
  it('does not run a disabled command', () => {
    const run = vi.fn()
    cleanups.push(registerCommand(command('file.export-csv', 'Экспорт', { enabled: false, run })))

    expect(runFromPalette('file.export-csv')).toBe(false)
    expect(run).not.toHaveBeenCalled()
  })

  it('runs an enabled command', () => {
    const run = vi.fn()
    cleanups.push(registerCommand(command('file.open', 'Открыть', { run })))

    expect(runFromPalette('file.open')).toBe(true)
    expect(run).toHaveBeenCalledTimes(1)
  })
})

describe('hotkeyLabel', () => {
  it('shows key codes as the letters printed on the keyboard', () => {
    expect(hotkeyLabel('Ctrl+Shift+KeyS')).toBe('Ctrl+Shift+S')
    expect(hotkeyLabel('Digit2')).toBe('2')
    expect(hotkeyLabel('Escape')).toBe('Esc')
  })
})
