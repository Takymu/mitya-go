// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../src/App'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { createDataStore, type DataStore, type Transport } from '../src/data/store'
import { I18nProvider } from '../src/i18n/I18nProvider'
import { KernelError } from '../src/kernel/client'
import type { PlanView } from '../src/kernel/types'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

vi.mock('../src/components/MapView', () => ({ MapView: () => null }))

interface Mounted {
  root: Root
  node: HTMLElement
  command: ReturnType<typeof vi.fn>
  store: DataStore
}

const mounted: Mounted[] = []
let tagsEnabledForUndo = false

function json(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as Response
}

function planView(undo: PlanView['undo'] = fixture('kernel.plan').undo): PlanView {
  return { ...fixture('kernel.plan'), undo }
}

async function mountApp(store: DataStore): Promise<Mounted> {
  const command = vi.spyOn(store.transport, 'command')
  const node = document.createElement('div')
  document.body.appendChild(node)
  const root = createRoot(node)
  await act(async () => {
    root.render(
      <I18nProvider>
        <DataContext.Provider value={store}>
          <App />
        </DataContext.Provider>
      </I18nProvider>,
    )
  })
  await tick(6)
  const entry = { root, node, command, store }
  mounted.push(entry)
  return entry
}

function planQuery(undo: PlanView['undo']): Partial<Transport> {
  const base = fixtureTransport()
  return {
    query: async (name, args) => (name === 'kernel.plan' ? (planView(undo) as never) : base.query(name, args)),
  }
}

async function press(init: KeyboardEventInit) {
  await act(async () => {
    window.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }))
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
}

beforeEach(() => {
  tagsEnabledForUndo = false
  HTMLDialogElement.prototype.showModal = function () { this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false }
  window.history.replaceState(null, '', '/?day=demo&plan=p-0102')
  HTMLElement.prototype.scrollIntoView = vi.fn()
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url === '/api/scenarios' || url.startsWith('/api/saved')) {
        return json([])
      }
      if (url.startsWith('/api/plugins')) {
        return json(tagsEnabledForUndo ? [{ enabled: true, manifest: { id: 'tags', frontend: false } }] : [])
      }
      if (url.startsWith('/api/queries/kernel.day')) {
        return json(fixture('kernel.day'))
      }
      if (url.startsWith('/api/queries/tags.list')) {
        return json([])
      }
      if (url.startsWith('/api/i18n/')) {
        return json({ 'manual-edit': { move: 'Отменить перенос', pin: 'Отменить закрепление' }, kernel: { 'undo.no-move': 'Отменить перенос нельзя: после него был новый расчёт' } })
      }
      if (url.startsWith('/api/plans/current')) {
        return json(null)
      }
      return json({}, 404)
    }),
  )
})

afterEach(async () => {
  for (const { root, node } of mounted.splice(0)) {
    await act(async () => root.unmount())
    node.remove()
  }
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('plan undo', () => {
  it('edits the kernel on ctrl z and cmd z with the plan version', async () => {
    const { command } = await mountApp(createDataStore(fixtureTransport()))

    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })
    await press({ code: 'KeyZ', key: 'z', metaKey: true })

    expect(command).toHaveBeenCalledTimes(2)
    expect(command.mock.calls[0][0]).toMatchObject({ name: 'kernel.undo', day_id: 'demo', plan_id: 'p-0102', expected_version: 2 })
    expect(command.mock.calls[1][0]).toMatchObject({ name: 'kernel.undo' })
  })

  it('uses plan-scoped undo for a transferred order while tags are enabled', async () => {
    tagsEnabledForUndo = true
    const move = { ...fixture('kernel.plan').undo!, action: 'manual-edit.move' }
    const { command } = await mountApp(createDataStore(fixtureTransport(planQuery(move))))
    await tick(4)
    expect(vi.mocked(fetch).mock.calls.some(([input]) => String(input).startsWith('/api/queries/tags.list'))).toBe(true)

    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })

    expect(command.mock.calls[0][0]).toMatchObject({ name: 'kernel.undo', day_id: 'demo', plan_id: 'p-0102', expected_version: 2 })
    expect(vi.mocked(fetch).mock.calls.some(([input]) => String(input) === '/api/commands')).toBe(false)
  })

  it('does not send a day-scoped undo when this plan has no undo entry', async () => {
    tagsEnabledForUndo = true
    const { command, node } = await mountApp(createDataStore(fixtureTransport(planQuery(null))))
    await tick(4)

    expect((await undoItem(node)).disabled).toBe(true)
    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })

    expect(command).not.toHaveBeenCalled()
    expect(vi.mocked(fetch).mock.calls.some(([input]) => String(input) === '/api/commands')).toBe(false)
  })

  it('undoes a newer tag first, then the current plan move', async () => {
    tagsEnabledForUndo = true
    window.history.replaceState(null, '', '/?day=demo&plan=p-0102&orders=V-009')
    const regularFetch = vi.mocked(fetch)
    const sent: Array<Record<string, unknown>> = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === '/api/commands') {
        sent.push(JSON.parse(String(init?.body)))
        return json({ seq: sent.length === 1 ? 11 : 12, day_id: 'demo', plan_id: null, version: null, result: {} })
      }
      return regularFetch(input)
    }))
    const { command, node } = await mountApp(createDataStore(fixtureTransport()))
    const open = node.querySelector<HTMLButtonElement>('.tag-editor-open')
    expect(open).not.toBeNull()
    await act(async () => open!.click())
    const input = node.querySelector<HTMLInputElement>('.tag-editor-form input')!
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      setter.call(input, 'Проверить')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => {
      node.querySelector<HTMLButtonElement>('.tag-editor-form button[type=submit]')!.click()
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
    await tick(4)
    expect((await undoItem(node)).disabled).toBe(false)
    input.blur()

    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })
    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })

    expect(sent.map((call) => call.name)).toEqual(['tags.add', 'kernel.undo'])
    expect(sent[1]).toMatchObject({ name: 'kernel.undo', day_id: 'demo' })
    expect(sent[1]).not.toHaveProperty('plan_id')
    expect(command.mock.calls[0][0]).toMatchObject({ name: 'kernel.undo', day_id: 'demo', plan_id: 'p-0102', expected_version: 2 })
  })

  it('shows the last action in Edit and disables undo without one', async () => {
    const move = { ...fixture('kernel.plan').undo!, action: 'manual-edit.move' }
    const app = await mountApp(createDataStore(fixtureTransport(planQuery(move))))
    const button = await undoItem(app.node)
    expect(button?.textContent).toContain('Отменить передачу')
    expect(button?.disabled).toBe(false)
    expect(button?.title).toMatch(/14:09/)

    const empty = await mountApp(createDataStore(fixtureTransport(planQuery(null))))
    const emptyButton = await undoItem(empty.node)
    expect(emptyButton?.disabled).toBe(true)
  })

  it('shows the kernel reason when the move cannot be undone', async () => {
    const reason = { key: 'kernel.undo.no-move', params: {} }
    const transport = fixtureTransport({ command: () => Promise.reject(new KernelError(422, { reasons: [reason] })) })
    await mountApp(createDataStore(transport))

    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })
    await tick(2)

    expect(document.querySelector('.fm-error')?.textContent).toContain('Отменить перенос нельзя')
  })

  it('disables the kernel undo instead of falling back to the legacy action while its view is unavailable', async () => {
    const transport: Partial<Transport> = {
      query: (name) => (name === 'kernel.tree' ? Promise.resolve(fixture('kernel.tree') as never) : Promise.reject(new KernelError(503))),
    }
    const { command, node } = await mountApp(createDataStore(fixtureTransport(transport)))
    const button = await undoItem(node)

    expect(button?.disabled).toBe(true)
    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })

    expect(command).not.toHaveBeenCalled()
  })

  it('opens and undoes through App, then shows the returned routes and KPIs with no undo left', async () => {
    let undone = false
    const base = fixtureTransport()
    const transport: Partial<Transport> = {
      query: async (name) => {
        if (name === 'kernel.plan') {
          return (undone ? changedView() : planView()) as never
        }
        if (name === 'kernel.paths') {
          const paths = fixture('kernel.paths')
          return (undone ? { ...paths, plan: { id: 'p-0102', version: 3 } } : paths) as never
        }
        if (name === 'kernel.tree') {
          return (undone ? changedTree() : fixture('kernel.tree')) as never
        }
        return base.query(name)
      },
      command: async (call) => {
        const committed = await base.command(call)
        if (call.name === 'kernel.undo') {
          undone = true
        }
        return committed
      },
    }
    const { command, node } = await mountApp(createDataStore(transport))

    const button = await undoItem(node)
    expect(button.disabled).toBe(false)
    expect(figuresOf('Авария 14:07')).toContain('10')
    expect(orderRow('V-009')?.textContent).toContain('Инженер 07')

    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })
    await tick(8)

    expect(command.mock.calls[0][0]).toMatchObject({ name: 'kernel.undo', day_id: 'demo', plan_id: 'p-0102', expected_version: 2 })
    expect(node.querySelector<HTMLButtonElement>('.fm-undo')?.disabled).toBe(true)
    expect(figuresOf('Авария 14:07')).toContain('11')
    expect(orderRow('V-009')?.textContent).toContain('Инженер 10')
  })
})
function changedView(): PlanView {
  const view = structuredClone(fixture('kernel.plan'))
  const moved = view.routes.E07.visits.shift()!
  view.plan!.routes.E07 = view.plan!.routes.E07.filter((id) => id !== moved.order_id)
  view.plan!.routes.E10 = [...view.plan!.routes.E10, moved.order_id]
  view.routes.E10 = { ...view.routes.E10, visits: [...view.routes.E10.visits, moved] }
  view.plan!.version = 3
  view.undo = null
  view.metrics = view.metrics.map((metric) => {
    if (metric.key === 'kernel.distance') {
      return { ...metric, value: 58000 }
    }
    return metric
  })
  return view
}

function changedTree() {
  const tree = structuredClone(fixture('kernel.tree'))
  for (const folder of tree.folders) {
    for (const day of folder.days) {
      for (const row of day.plans) {
        if (row.plan.id === 'p-0102') {
          row.metrics = row.metrics.map((metric) => {
            if (metric.key === 'kernel.placed') {
              return { ...metric, value: 11 }
            }
            if (metric.key === 'kernel.distance') {
              return { ...metric, value: 58000 }
            }
            return metric
          })
        }
      }
    }
  }
  return tree
}

function figuresOf(name: string): string {
  const row = [...document.querySelectorAll('.tr-plan')].find((item) => item.textContent?.includes(name))
  return row?.querySelector('.tr-plan-figures')?.textContent ?? ''
}

function orderRow(id: string): Element | undefined {
  return [...document.querySelectorAll('.ls-row')].find((item) => item.textContent?.includes(id))
}

async function tick(times = 1) {
  for (let index = 0; index < times; index += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  }
}

async function undoItem(node: HTMLElement): Promise<HTMLButtonElement> {
  await act(async () => { node.querySelector<HTMLButtonElement>('.fm-box > button')!.click() })
  await act(async () => { [...node.querySelectorAll<HTMLButtonElement>('.fm-root > .fm-sub > button')].find((button) => button.textContent === 'Правка')!.click() })
  return node.querySelector<HTMLButtonElement>('.fm-undo')!
}

async function keyOn(target: Element, code: string, key = code) {
  await act(async () => { target.dispatchEvent(new KeyboardEvent('keydown', { code, key, bubbles: true, cancelable: true })) })
}

describe('application menu', () => {
  it('opens desktop categories, navigates submenus and returns focus on Escape', async () => {
    const { node } = await mountApp(createDataStore(fixtureTransport()))
    expect(node.querySelector('.sh-undo-button')).toBeNull()
    const trigger = node.querySelector<HTMLButtonElement>('.fm-box > button')!
    await act(async () => { trigger.click() })
    const categories = [...node.querySelectorAll<HTMLButtonElement>('.fm-root > .fm-sub > button')]
    expect(categories.map((button) => button.textContent)).toEqual(['Файл', 'Правка', 'Вид', 'Переход', 'Справка'])
    expect(document.activeElement).toBe(categories[0])
    await keyOn(categories[0], 'ArrowDown')
    expect(document.activeElement).toBe(categories[1])
    await keyOn(categories[1], 'Enter')
    expect(node.querySelector('.fm-undo')).toBe(document.activeElement)
    const edit = node.querySelector('[role=menu][aria-label="Правка"]')!
    const redo = [...edit.querySelectorAll<HTMLButtonElement>('button')].find((button) => button.textContent?.startsWith('Повторить'))!
    const remove = [...edit.querySelectorAll<HTMLButtonElement>('button')].find((button) => button.textContent?.startsWith('Удалить'))!
    expect(redo.disabled).toBe(true)
    expect(remove.disabled).toBe(true)
    await keyOn(document.activeElement!, 'ArrowDown')
    expect(document.activeElement?.textContent).toBe('НайтиCtrl+F')
    await keyOn(document.activeElement!, 'ArrowLeft')
    expect(document.activeElement).toBe(categories[1])
    await keyOn(categories[1], 'Escape')
    expect(trigger.getAttribute('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(trigger)
  })

  it('keeps file actions, opens shortcut help, and toggles the lists panel', async () => {
    const { node } = await mountApp(createDataStore(fixtureTransport()))
    const trigger = node.querySelector<HTMLButtonElement>('.fm-box > button')!
    await act(async () => { trigger.click() })
    const category = (label: string) => [...node.querySelectorAll<HTMLButtonElement>('.fm-root > .fm-sub > button')].find((button) => button.textContent === label)!
    await act(async () => { category('Файл').click() })
    expect(node.querySelector('[role=menu][aria-label="Файл"]')?.textContent).toContain('Сохранить планCtrl+S')
    await act(async () => { category('Переход').click() })
    expect(node.querySelector('[role=menu][aria-label="Переход"]')?.textContent).toContain('Планирование1')
    await act(async () => { category('Справка').click() })
    const help = node.querySelector('[role=menu][aria-label="Справка"]')!
    const shortcutsButton = help.querySelector<HTMLButtonElement>('button')!
    expect(help.querySelectorAll('button')).toHaveLength(1)
    expect(shortcutsButton.textContent).toBe('Сочетания клавиш')
    await act(async () => { shortcutsButton.click() })
    expect(node.querySelector('dialog.fm-shortcuts-dialog[open]')).not.toBeNull()
    expect(node.querySelector('.fm-shortcuts')?.textContent).toContain('Ctrl+S')
    expect(node.querySelectorAll('.fm-shortcut kbd')).not.toHaveLength(0)
    await act(async () => { node.querySelector<HTMLButtonElement>('.fm-shortcuts-dialog .icon')!.click() })
    expect(node.querySelector('.fm-shortcuts-dialog')).toBeNull()
    await act(async () => { trigger.click() })
    await act(async () => { category('Вид').click() })
    const before = node.querySelector('.sh-center')?.className
    const lists = [...node.querySelectorAll<HTMLButtonElement>('[role=menu][aria-label="Вид"] button')].find((button) => button.textContent === 'Списки')!
    await act(async () => { lists.click() })
    expect(node.querySelector('.sh-center')?.className).not.toBe(before)
    expect(trigger.getAttribute('aria-expanded')).toBe('false')
  })

  it('opens command search in a modal and closes it with Escape or a backdrop click', async () => {
    const { node } = await mountApp(createDataStore(fixtureTransport()))
    await press({ code: 'KeyK', key: 'л', ctrlKey: true })
    const dialog = node.querySelector<HTMLDialogElement>('dialog.cp-box')!
    expect(dialog.open).toBe(true)
    expect(dialog.querySelector('.cp-input')).not.toBeNull()
    await act(async () => dialog.dispatchEvent(new KeyboardEvent('keydown', { code: 'Escape', key: 'Escape', bubbles: true, cancelable: true })))
    expect(node.querySelector('.cp-box')).toBeNull()

    await press({ code: 'KeyK', key: 'л', ctrlKey: true })
    const reopened = node.querySelector<HTMLDialogElement>('dialog.cp-box')!
    vi.spyOn(reopened, 'getBoundingClientRect').mockReturnValue({ left: 100, right: 500, top: 100, bottom: 500 } as DOMRect)
    await act(async () => reopened.dispatchEvent(new MouseEvent('mousedown', { clientX: 0, clientY: 0, bubbles: true })))
    expect(node.querySelector('.cp-box')).toBeNull()
  })

  it('opens the existing palette with Ctrl+F and leaves text undo and redo to inputs', async () => {
    const previousScroll = HTMLElement.prototype.scrollIntoView
    HTMLElement.prototype.scrollIntoView = vi.fn()
    const { node, command } = await mountApp(createDataStore(fixtureTransport()))
    await press({ code: 'KeyF', key: 'а', ctrlKey: true })
    expect(node.querySelector('.cp-input')).not.toBeNull()
    const input = node.querySelector<HTMLInputElement>('.cp-input')!
    for (const init of [{ code: 'KeyZ', ctrlKey: true }, { code: 'KeyY', ctrlKey: true }, { code: 'KeyZ', ctrlKey: true, shiftKey: true }]) {
      let event!: KeyboardEvent
      await act(async () => {
        event = new KeyboardEvent('keydown', { ...init, bubbles: true, cancelable: true })
        input.dispatchEvent(event)
      })
      expect(event.defaultPrevented).toBe(false)
    }
    expect(command).not.toHaveBeenCalled()
    HTMLElement.prototype.scrollIntoView = previousScroll
  })
})
