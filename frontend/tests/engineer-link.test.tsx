// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { hasFieldEvents } from '../src/day/day-mode'
import * as client from '../src/kernel/client'
import type { Committed, PluginStatus } from '../src/kernel/types'
import { kernelOf } from '../src/kernel/useKernel'
import plugin from '../src/plugins/engineer-link'
import { setLang } from '../src/i18n/i18n'
import type { SlotProps } from '../src/slots/types'
import { qrMatrix } from '../src/plugins/engineer-link/qr'
import { readUrlState } from '../src/state/url-state'
import fieldPlugins from './fixtures/kernel/field-events-plugins.json'
import basePlugins from './fixtures/kernel/plugins.json'
import reference from './fixtures/qr/segno-reference.json'

const rows = (matrix: boolean[][]) => matrix.map((row) => row.map((dark) => (dark ? '1' : '0')).join(''))

describe('engineer link QR', () => {
  it.each(Object.entries(reference))('matches the segno matrix for %s', (text, expected) => {
    expect(rows(qrMatrix(text, expected.mask))).toEqual(expected.rows)
  })

  it('picks a mask by itself and keeps the size of the version', () => {
    const [text, expected] = Object.entries(reference)[0]
    expect(qrMatrix(text)).toHaveLength(expected.rows.length)
  })

  it('refuses text longer than the largest supported version', () => {
    expect(() => qrMatrix('x'.repeat(400))).toThrow(/longer/)
  })
})

describe('engineer link section', () => {
  const Section = plugin.slots!['engineer-card']!
  const props: SlotProps = { dayId: 'demo', planId: 'p1', planVersion: 1, selection: { orders: [], engineers: ['E09'] }, at: 600, workspace: 'day' }
  const url = 'http://10.0.0.5:8000/?page=engineer-app.day&day=demo&engineers=E09#token=issued-token'
  const committed = (link = url): Committed => ({ seq: 1, day_id: 'demo', plan_id: null, version: null, result: { url: link } })
  let root: Root | null = null
  let host: HTMLDivElement

  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    setLang('ru')
    vi.spyOn(client, 'query').mockResolvedValue([])
    vi.spyOn(client, 'command').mockResolvedValue(committed())
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value() { this.open = true } })
    host = document.createElement('div')
    document.body.append(host)
  })

  afterEach(() => {
    act(() => root?.unmount())
    root = null
    host.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  async function mount(next = props) {
    root ??= createRoot(host)
    await act(async () => root!.render(<Section {...next} />))
  }

  async function clickIssue() {
    await act(async () => host.querySelector<HTMLButtonElement>('button')!.click())
  }

  it('issues a token link only after an explicit press and draws its QR', async () => {
    await mount()
    expect(client.command).not.toHaveBeenCalled()
    expect(host.querySelector('a')).toBeNull()
    expect(host.querySelector('.el-qr')).toBeNull()
    expect(host.textContent).toContain('Выдать ссылку')
    await clickIssue()
    expect(client.command).toHaveBeenCalledTimes(1)
    expect(client.command).toHaveBeenCalledWith({ name: 'engineer-link.issue', day_id: 'demo', args: { engineer_id: 'E09' } })
    expect(host.querySelector('a')?.getAttribute('href')).toBe(url)
    expect(readUrlState(new URL(host.querySelector('a')!.href).search).day).toBe(props.dayId)
    expect(new URL(host.querySelector('a')!.href).hash).toBe('#token=issued-token')
    expect(host.querySelector('.el-qr')?.getAttribute('aria-label')).toBe('QR приложения инженера')
  })

  it('disables issuance while pending and discards a late link after selection changes', async () => {
    let finish!: (result: Committed) => void
    vi.mocked(client.command).mockReturnValueOnce(new Promise((resolve) => { finish = resolve }))
    await mount()
    await act(async () => {
      const button = host.querySelector<HTMLButtonElement>('button')!
      button.click()
      button.click()
    })
    expect(client.command).toHaveBeenCalledTimes(1)
    expect(host.querySelector('button')?.disabled).toBe(true)
    expect(host.textContent).toContain('Выдаём ссылку…')
    await mount({ ...props, selection: { orders: [], engineers: ['E10'] } })
    await act(async () => finish(committed()))
    expect(host.querySelector('a')).toBeNull()
    await clickIssue()
    expect(client.command).toHaveBeenLastCalledWith({ name: 'engineer-link.issue', day_id: 'demo', args: { engineer_id: 'E10' } })
    await mount({ ...props, dayId: 'another-day' })
    expect(host.querySelector('a')).toBeNull()
  })

  it('shows a Russian error and permits retry without exposing a link', async () => {
    vi.mocked(client.command).mockRejectedValueOnce(new Error('network failure'))
    await mount()
    await clickIssue()
    expect(host.querySelector('[role="alert"]')?.textContent).toBe('Не удалось выдать ссылку. Попробуйте ещё раз.')
    expect(host.querySelector('a')).toBeNull()
    expect(host.querySelector('button')?.disabled).toBe(false)
    await clickIssue()
    expect(host.querySelector('[role="alert"]')).toBeNull()
    expect(host.querySelector('a')?.getAttribute('href')).toBe(url)
  })

  it('rejects a successful response without a link', async () => {
    vi.mocked(client.command).mockResolvedValueOnce({ ...committed(), result: {} })
    await mount()
    await clickIssue()
    expect(host.querySelector('[role="alert"]')).not.toBeNull()
    expect(host.querySelector('.el-qr')).toBeNull()
  })

  async function openRevoke() {
    await act(async () => host.querySelector<HTMLButtonElement>('.el-body button')!.click())
  }

  async function confirmRevoke() {
    await act(async () => host.querySelector<HTMLButtonElement>('dialog .danger')!.click())
  }

  it('confirms device revocation and returns to link issuance', async () => {
    await mount()
    await clickIssue()
    await openRevoke()
    expect(document.activeElement?.textContent).toBe('Отмена')
    expect(client.command).toHaveBeenCalledTimes(1)
    await confirmRevoke()
    expect(client.command).toHaveBeenLastCalledWith({ name: 'engineer-link.revoke', day_id: 'demo', args: { engineer_id: 'E09' } })
    expect(host.querySelector('a')).toBeNull()
    expect(host.querySelector('.el-qr')).toBeNull()
    expect(host.querySelector('dialog')).toBeNull()
    expect(document.activeElement).toBe(host.querySelector('button'))
    await clickIssue()
    expect(host.querySelector('a')?.getAttribute('href')).toBe(url)
  })

  it('keeps the issued link when revocation is cancelled by button or Escape', async () => {
    await mount()
    await clickIssue()
    await openRevoke()
    await act(async () => host.querySelector<HTMLButtonElement>('dialog button')!.click())
    expect(host.querySelector('dialog')).toBeNull()
    expect(document.activeElement).toBe(host.querySelector('.el-body button'))
    await openRevoke()
    await act(async () => host.querySelector('dialog')!.dispatchEvent(new Event('cancel', { bubbles: false, cancelable: true })))
    expect(host.querySelector('dialog')).toBeNull()
    expect(host.querySelector('a')?.getAttribute('href')).toBe(url)
    expect(client.command).toHaveBeenCalledTimes(1)
  })

  it('retains the link and offers retry when revocation fails', async () => {
    await mount()
    await clickIssue()
    vi.mocked(client.command).mockRejectedValueOnce(new Error('network failure'))
    await openRevoke()
    await confirmRevoke()
    expect(host.querySelector('a')?.getAttribute('href')).toBe(url)
    expect(host.querySelector('[role="alert"]')?.textContent).toBe('Не удалось отвязать устройство. Попробуйте ещё раз.')
    expect(document.activeElement).toBe(host.querySelector('.el-body button'))
    await openRevoke()
    await confirmRevoke()
    expect(host.querySelector('a')).toBeNull()
    expect(host.querySelector('[role="alert"]')).toBeNull()
  })

  it('blocks duplicate revocation and leaves the next engineer link untouched', async () => {
    await mount()
    await clickIssue()
    let finish!: (result: Committed) => void
    vi.mocked(client.command).mockReturnValueOnce(new Promise((resolve) => { finish = resolve }))
    await openRevoke()
    await act(async () => {
      const button = host.querySelector<HTMLButtonElement>('dialog .danger')!
      button.click()
      button.click()
    })
    expect(client.command).toHaveBeenCalledTimes(2)
    expect(host.querySelector<HTMLButtonElement>('dialog .danger')!.disabled).toBe(true)
    await mount({ ...props, selection: { orders: [], engineers: ['E10'] } })
    await clickIssue()
    await act(async () => finish(committed()))
    expect(host.querySelector('a')?.getAttribute('href')).toBe(url)
    expect(host.querySelector('dialog')).toBeNull()
    expect(client.command).toHaveBeenLastCalledWith({ name: 'engineer-link.issue', day_id: 'demo', args: { engineer_id: 'E10' } })
  })

  it('draws nothing without a day or selected engineer', () => {
    expect(renderToString(<Section {...props} selection={{ orders: [], engineers: [] }} />)).toBe('')
    expect(renderToString(<Section {...props} dayId={null} />)).toBe('')
  })
})

describe('field events provider', () => {
  it('opens execution only when field events and the engineer link are both enabled', () => {
    const field = fieldPlugins as unknown as PluginStatus[]
    expect(hasFieldEvents(kernelOf({ state: 'on', plugins: field }))).toBe(true)
    expect(hasFieldEvents(kernelOf({ state: 'on', plugins: field.map((status) => ({ ...status, enabled: false })) }))).toBe(false)
    expect(hasFieldEvents(kernelOf({ state: 'on', plugins: field.filter((status) => status.manifest.id !== 'engineer-link') }))).toBe(false)
    expect(hasFieldEvents(kernelOf({ state: 'on', plugins: basePlugins as unknown as PluginStatus[] }))).toBe(false)
    expect(hasFieldEvents(kernelOf({ state: 'off', plugins: [] }))).toBe(false)
  })
})
