import { renderToString } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { fixture } from '../src/data/fixture-transport'
import { forgetCompute, rememberCompute } from '../src/data/last-compute'
import { setServerDictionaries } from '../src/i18n/i18n'
import type { Message } from '../src/kernel/types'
import { PlanRow } from '../src/tree/PlanRow'
import { fromKernelTree, type TreePlan } from '../src/tree/project-tree'

const LIMIT: Message = { key: 'kernel.search.limited', params: { seconds: 2 } }
const ENGINE: Message = { key: 'kernel.engine.unavailable', params: { engine: 'engine-rust', next: 'engine-ortools' } }

const SERVER = {
  ru: {
    'emergency-dispatch': { assigned: 'Авария {order} у {engineer} в {at}' },
    kernel: {
      'search.limited': 'Поиск остановлен по пределу времени {seconds} с',
      'engine.unavailable': 'Движок {engine} недоступен, расчёт выполнен на движке {next}',
    },
  },
}

function plan(id: string): TreePlan {
  const found = fromKernelTree(fixture('kernel.tree')).flatMap((project) => project.plans).find((item) => item.id === id)
  if (found === undefined) {
    throw new Error(`no plan ${id}`)
  }
  return found
}

function row(item: TreePlan): string {
  return renderToString(
    <PlanRow plan={item} current={false} locked={false} openTotal={null} onOpen={() => undefined} onHover={() => undefined} onCompare={null} onSelect={null} />,
  )
}

beforeEach(() => {
  setServerDictionaries(SERVER)
})

afterEach(() => {
  setServerDictionaries({ ru: {}, en: {} })
  forgetCompute()
})

describe('plan notes', () => {
  it('keeps estimation notes behind a labeled button', () => {
    const html = row({ ...plan('p-0102'), notes: [LIMIT, ENGINE] })

    expect(html).toContain('Оценки: 2')
    expect(html).toContain('Как посчитаны времена в этом плане')
    expect(html).toContain('aria-expanded="false"')
    expect(html).not.toContain('Поиск остановлен по пределу времени 2 с')
  })

  it('reads the notes of a kernel plan and leaves a plan without notes unmarked', () => {
    expect(row(plan('p-0102'))).toContain('Оценки: 1')
    expect(row(plan('p-0101'))).not.toContain('Оценки:')
  })

  it('names the engine switch on the row itself', () => {
    const html = row({ ...plan('p-0101'), notes: [{ key: 'kernel.engine.fallback', params: { engine: 'engine-external', next: 'engine-ortools' } }] })

    expect(html).toContain('OR-Tools вместо Rust')
  })
})

describe('plan row while another plan is calculating', () => {
  it('opens the plan and keeps acceptance unavailable', () => {
    const html = renderToString(
      <PlanRow plan={plan('p-0101')} current={false} locked={false} busy openTotal={null} onOpen={() => undefined} onHover={() => undefined} onCompare={null} onSelect={() => undefined} />,
    )

    expect(html).toMatch(/<button[^>]*class="tr-plan-open"(?![^>]*disabled)/)
    expect(html).toMatch(/aria-label="[^"]*"[^>]*title="[^"]*"[^>]*disabled=""[^>]*>/)
  })
})

describe('plan progress', () => {
  it('shows the operation progress in percent while the plan is calculating', () => {
    rememberCompute({ state: 'running', progress: 0.37, message: null, planId: null })

    expect(row({ ...plan('p-0101'), running: true })).toContain('37 %')
  })

  it('keeps the percent of a running plan without a compute status', () => {
    expect(row({ ...plan('p-0101'), running: true, progress: 0.5 })).toContain('50 %')
    expect(row(plan('p-0101'))).not.toContain('%')
  })
})

describe('recommended plan', () => {
  it('marks only the recommended row of a variants group', () => {
    const marked = fromKernelTree(fixture('kernel.tree')).flatMap((project) => project.plans).filter((item) => item.recommended)
    expect(marked.map((item) => item.id)).toEqual(['p-0201'])

    expect(row(plan('p-0201'))).toContain('Рекомендуется')
    expect(row(plan('p-0202'))).not.toContain('Рекомендуется')
  })
})
