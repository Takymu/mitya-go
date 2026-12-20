// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import { DEFAULT_PARAMS } from '../components/PlanControl'
import { PlanSettingsDialog } from './PlanSettingsDialog'

const { planDay, setParams, close } = vi.hoisted(() => ({ planDay: vi.fn(), setParams: vi.fn(), close: vi.fn() }))
vi.mock('../shell/editor-context', () => ({ useEditor: () => ({
  days: [{ id: 'legacy', name: 'День', date: '2026-10-20' }], dayId: 'legacy', params: DEFAULT_PARAMS, setParams,
  plan: null, simTouched: false, busy: false, kernel: { state: 'off', plugins: [] }, kernelDay: false,
  actions: { planDay, continueDay: vi.fn() }, dialogs: { open: { name: 'plan-settings' }, close },
}) }))
vi.mock('../data/hooks', () => ({ useSettingsView: () => ({ data: null }) }))
vi.mock('../i18n/I18nProvider', () => ({ useT: () => (key: string) => key }))
vi.mock('../components/PlanControl', async (importOriginal) => ({
  ...await importOriginal<typeof import('../components/PlanControl')>(),
  PlanParamsFields: ({ params, onParams, objectives }: { params: typeof DEFAULT_PARAMS; onParams: (params: typeof DEFAULT_PARAMS) => void; objectives: string[] }) =>
    objectives.includes('min_distance') ? <button onClick={() => onParams({ ...params, objective: 'min_distance' })}>Меньше километров</button> : null,
}))
vi.mock('./PresetsPage', () => ({ PresetsPage: () => <div>preset-selector</div> }))
vi.mock('./SettingsDialog', () => ({ Modal: ({ children, footer }: { children: React.ReactNode; footer: React.ReactNode }) => <div>{children}{footer}</div> }))
vi.mock('./SettingsGroup', () => ({ SettingsGroup: ({ children, hidden }: { children: React.ReactNode; hidden: boolean }) => hidden ? null : <div>{children}</div> }))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('uses supported objective controls for a legacy day instead of ineffective presets', () => {
  const host = document.createElement('div')
  const root = createRoot(host)
  act(() => root.render(<PlanSettingsDialog />))
  expect(host.textContent).not.toContain('preset-selector')
  const objective = [...host.querySelectorAll('button')].find((button) => button.textContent === 'Меньше километров')
  expect(objective).toBeDefined()
  act(() => objective!.click())
  const run = [...host.querySelectorAll('button')].find((button) => button.textContent === 'ui.settings.plan.run')
  expect(run).toBeDefined()
  act(() => run!.click())
  expect(planDay).toHaveBeenCalledWith(expect.objectContaining({ params: expect.objectContaining({ objective: 'min_distance' }) }))
  expect(planDay.mock.calls[0][0].variants).toBeUndefined()
  act(() => root.unmount())
})
