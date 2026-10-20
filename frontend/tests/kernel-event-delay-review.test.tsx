// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it } from 'vitest'

import { ReviewSchedule } from '../src/components/ReviewSchedule'
import { fixture } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import { kernelEventRecord } from '../src/day/kernel-events'
import { setLang } from '../src/i18n/i18n'
import { hhmm, minutes } from '../src/time'

it('keeps a delayed engineer visible in the default changed-routes review', async () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  setLang('ru')
  const { scenario, plan: before } = kernelDisplay(fixture('kernel.plan'), null)!
  const route = before.routes.find((candidate) => candidate.stops.length > 0)!
  const after = {
    ...before,
    id: 'delayed-plan',
    routes: before.routes.map((candidate) => candidate === route ? {
      ...candidate,
      stops: candidate.stops.map((stop) => ({ ...stop, start: hhmm(minutes(stop.start) + 30), finish: hhmm(minutes(stop.finish) + 30) })),
    } : candidate),
  }
  const record = kernelEventRecord({ type: 'engineer_delayed', time: '09:00', engineer_id: route.engineer_id, minutes: 30 }, before, after)
  const host = document.createElement('div')
  const root = createRoot(host)
  try {
    await act(async () => root.render(<ReviewSchedule title="Изменения" label="Изменения" before={before} after={after} changes={record.changes} scenario={scenario} onClose={() => undefined} />))
    expect(record.diff.routes_changed).toEqual([route.engineer_id])
    expect(host.querySelectorAll('.g-row')).toHaveLength(1)
    expect(host.textContent).toContain(scenario.engineers.find((engineer) => engineer.id === route.engineer_id)!.name)
  } finally {
    await act(async () => root.unmount())
  }
})
