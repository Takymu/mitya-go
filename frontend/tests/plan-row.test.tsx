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
  it('keeps the notes short in the row and shows their text in a described tooltip', () => {
    const html = row({ ...plan('p-0102'), notes: [LIMIT, ENGINE] })
    const notesId = 'tr-notes-p-0102'

    expect(html).toContain('Заметки: 2')
    expect(html).toContain(`aria-describedby="${notesId}"`)
    expect(html).toContain(`id="${notesId}" role="tooltip"`)
    expect(html.indexOf('Поиск остановлен по пределу времени 2 с')).toBeLessThan(html.indexOf('Движок engine-rust недоступен'))
  })

  it('reads the notes of a kernel plan and leaves a plan without notes unmarked', () => {
    expect(row(plan('p-0102'))).toContain('Авария SOS-1407 у E07 в 847')
    expect(row(plan('p-0101'))).not.toContain('Заметки:')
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
