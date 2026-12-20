import { describe, expect, it } from 'vitest'

import { DEFAULT_PARAMS, type PlanParamsUi } from '../src/components/PlanControl'
import { kernelComputeArgs } from '../src/data/useKernelPlanning'
import { fixture } from '../src/data/fixture-transport'

const BASE = fixture('kernel.plan').plan.params

function params(patch: Partial<PlanParamsUi> = {}): PlanParamsUi {
  return { ...DEFAULT_PARAMS, ...patch }
}

describe('kernel compute parameters', () => {
  it('keeps the configured no-improvement search limit', () => {
    const base = { ...BASE, settings: { ...BASE.settings, kernel: { ...BASE.settings.kernel, no_improve_s: 30 } } }
    const args = kernelComputeArgs(params({ timeLimit: 60 }), base) as { settings: { kernel: Record<string, unknown> } }

    expect(args.settings.kernel).toMatchObject({ time_limit_s: 60, no_improve_s: 30 })
  })
  it('keeps zero as an explicit no-improvement limit', () => {
    const base = { ...BASE, settings: { ...BASE.settings, kernel: { no_improve_s: 0 } } }
    const args = kernelComputeArgs(params(), base) as { settings: { kernel: Record<string, unknown> } }

    expect(args.settings.kernel.no_improve_s).toBe(0)
  })

  it('derives a search stop only when no value is configured', () => {
    const base = { ...BASE, settings: { ...BASE.settings, kernel: {} } }
    const args = kernelComputeArgs(params({ timeLimit: 35 }), base) as { settings: { kernel: Record<string, unknown> } }

    expect(args.settings.kernel.no_improve_s).toBe(11)
  })

  it('builds the named selected presets with their own goals and common settings', () => {
    const goals = ['min_engineers', 'min_distance', 'balanced', 'rating_priority'] as const
    const selected = goals.map((objective) => ({ name: objective, params: params({ objective, timeLimit: 12, lunch: true }) }))
    const args = kernelComputeArgs(params(), BASE, selected) as { variants: { name: string; plugins: string[]; settings: Record<string, Record<string, unknown>> }[] }
    expect(args.variants.map((variant) => variant.name)).toEqual(goals)
    expect(args.variants[0].settings['fleet-size'].min_engineers).toBe(true)
    expect(args.variants[1].plugins).not.toContain('fleet-size')
    expect(args.variants[2].plugins).toContain('load-balance')
    expect(args.variants[3].settings.rating.priority).toBe(true)
    expect(args.variants.every((variant) => variant.settings.kernel.time_limit_s === 12 && variant.plugins.includes('lunch-break'))).toBe(true)
    const one = kernelComputeArgs(params(), BASE, [selected[3]]) as { variants: { name: string }[] }
    expect(one.variants.map((variant) => variant.name)).toEqual(['rating_priority'])
  })

  it('requests three objective variants in auto mode and keeps explicit objectives single', () => {
    const auto = kernelComputeArgs(params({ objective: 'auto', timeLimit: 15, lunch: true }), BASE) as { variants: { plugins: string[]; settings: Record<string, Record<string, unknown>> }[] }
    expect(auto.variants).toHaveLength(3)
    expect(auto.variants[0].plugins).toContain('fleet-size')
    expect(auto.variants[0].settings['fleet-size']).toMatchObject({ min_engineers: true, engineers: null })
    expect(auto.variants[1].plugins).not.toContain('fleet-size')
    expect(auto.variants[1].plugins).not.toContain('load-balance')
    expect(auto.variants[2].plugins).toContain('load-balance')
    for (const variant of auto.variants) {
      expect(variant.settings.kernel.time_limit_s).toBe(15)
      expect(variant.plugins).toContain('lunch-break')
      expect(variant).not.toHaveProperty('variants')
    }
    for (const objective of ['min_engineers', 'min_distance', 'balanced', 'rating_priority'] as const) {
      expect(kernelComputeArgs(params({ objective }), BASE)).not.toHaveProperty('variants')
    }
  })

  it('maps the planning form time limit and preserves the configured search stop', () => {
    const args = kernelComputeArgs(params({ timeLimit: 35 }), BASE) as { plugins: string[]; settings: Record<string, Record<string, unknown>> }

    expect(args.settings.kernel.time_limit_s).toBe(35)
    expect(args.settings.kernel.no_improve_s).toBe(6)
    expect(args.settings.kernel.engine).toBe('engine-ortools')
    expect(args.plugins).toContain('engine-ortools')
  })

  it('switches the lunch, duration and start plugins with the form', () => {
    const office = kernelComputeArgs(params({ lunch: true, variableDuration: true, startMode: 'office' }), BASE) as { plugins: string[]; settings: Record<string, Record<string, unknown>> }
    expect(office.plugins).toContain('lunch-break')
    expect(office.plugins).toContain('duration-variable')
    expect(office.plugins).toContain('start-office')
    expect(office.plugins).not.toContain('start-home')
    expect(office.settings['start-office'].mode).toBe('office')

    const home = kernelComputeArgs(params({ startMode: 'home' }), BASE) as { plugins: string[]; settings: Record<string, Record<string, unknown>> }
    expect(home.plugins).toContain('start-home')
    expect(home.plugins).not.toContain('start-office')
    expect(home.settings['start-home']).toMatchObject({ everyone: true, engineers: [] })

    const plain = kernelComputeArgs(params(), BASE) as { plugins: string[] }
    expect(plain.plugins).not.toContain('lunch-break')
  })

  it('sets the engineer count and the rating priority of the form', () => {
    const args = kernelComputeArgs(params({ engineerCount: 9, objective: 'rating_priority' }), BASE) as { plugins: string[]; settings: Record<string, Record<string, unknown>> }

    expect(args.plugins).toContain('fleet-size')
    expect(args.settings['fleet-size'].engineers).toBe(9)
    expect(args.settings.rating.priority).toBe(true)
  })

  it('maps each objective to its own kernel plugins and settings', () => {
    const auto = kernelComputeArgs(params({ objective: 'auto' }), BASE) as { plugins: string[]; settings: Record<string, Record<string, unknown>> }
    expect(auto.plugins).toContain('fleet-size')
    expect(auto.settings['fleet-size']).toMatchObject({ min_engineers: true, engineers: null })
    expect(auto.plugins).not.toContain('load-balance')

    const distance = kernelComputeArgs(params({ objective: 'min_distance' }), BASE) as { plugins: string[]; settings: Record<string, Record<string, unknown>> }
    expect(distance.plugins).not.toContain('fleet-size')
    expect(distance.plugins).not.toContain('load-balance')

    const balanced = kernelComputeArgs(params({ objective: 'balanced' }), BASE) as { plugins: string[]; settings: Record<string, Record<string, unknown>> }
    expect(balanced.plugins).toContain('load-balance')
    expect(balanced.plugins).not.toContain('fleet-size')

    const rating = kernelComputeArgs(params({ objective: 'rating_priority' }), BASE) as { plugins: string[]; settings: Record<string, Record<string, unknown>> }
    expect(rating.plugins).toContain('rating')
    expect(rating.settings.rating.priority).toBe(true)
    expect(rating.plugins).not.toContain('fleet-size')
  })

  it('keeps the engineer count free for min_engineers even after the slider was used', () => {
    const args = kernelComputeArgs(params({ objective: 'min_engineers', engineerCount: 9 }), BASE) as { plugins: string[]; settings: Record<string, Record<string, unknown>> }

    expect(args.plugins).toContain('fleet-size')
    expect(args.settings['fleet-size']).toMatchObject({ min_engineers: true, engineers: null })
  })

  it('keeps the source start plugins when the form keeps the input start places', () => {
    const base = { ...BASE, plugins: [...BASE.plugins, 'start-office', 'start-home'] }
    const args = kernelComputeArgs(params({ startMode: 'existing' }), base) as { plugins: string[] }

    expect(args.plugins).toContain('start-office')
    expect(args.plugins).toContain('start-home')
  })

  it('sends part of the engineers from home and the rest from the office in the default mixed mode', () => {
    expect(DEFAULT_PARAMS.startMode).toBe('mixed')
    const base = { ...BASE, plugins: [...BASE.plugins.filter((id) => id !== 'start-home' && id !== 'start-office'), 'start-office'] }
    const args = kernelComputeArgs(params(), base) as { plugins: string[]; settings: Record<string, Record<string, unknown>> }

    expect(args.plugins.indexOf('start-home')).toBeGreaterThanOrEqual(0)
    expect(args.plugins.indexOf('start-home')).toBeLessThan(args.plugins.indexOf('start-office'))
    expect(args.settings['start-home']).toMatchObject({ everyone: false, share: 0.5 })
  })
})
