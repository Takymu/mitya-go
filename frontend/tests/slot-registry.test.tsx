import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToString } from 'react-dom/server'
import type { ReactNode } from 'react'
import { Slot, SlotContextProvider } from '../src/slots/Slot'
import { collectPlugins, pageFor } from '../src/slots/registry'
import type { FrontendPlugin, SlotProps } from '../src/slots/types'
import { KERNEL_OFF, kernelOf, type Kernel } from '../src/kernel/useKernel'
import { registerTool, useTools, type Tool } from '../src/tools/registry'
import type { PluginStatus } from '../src/kernel/types'
import pluginsFixture from './fixtures/kernel/plugins.json'

const statuses = pluginsFixture as unknown as PluginStatus[]
const kernel = kernelOf({ state: 'on', plugins: statuses })
const props: SlotProps = {
  dayId: 'demo',
  planId: 'p1',
  planVersion: 2,
  selection: { orders: [], engineers: ['E1'] },
  at: 600,
  workspace: 'planning',
}

function layer(id: string): FrontendPlugin {
  return { id, slots: { 'map-layer': (slot: SlotProps) => <i>{`${id} on ${slot.planId} at ${slot.at}`}</i> } }
}

function render(children: ReactNode, current: Kernel, plugins: FrontendPlugin[]): string {
  return renderToString(
    <SlotContextProvider value={props} kernel={current} plugins={plugins}>
      {children}
    </SlotContextProvider>,
  )
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('plugin registry', () => {
  it('skips a plugin whose id is not its folder name and a repeated id', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => undefined)

    const plugins = collectPlugins({
      '../plugins/reachability/index.ts': { default: layer('reachability') },
      '../plugins/reachability/index.tsx': { default: layer('reachability') },
      '../plugins/engineer-link/index.ts': { default: layer('engineer-card') },
      '../plugins/emergency-stress/index.tsx': {},
    })

    expect(plugins.map((plugin) => plugin.id)).toEqual(['reachability'])
    expect(error).toHaveBeenCalledTimes(3)
  })

  it('finds a page by its address without asking the kernel', () => {
    const Day = () => <b>day</b>
    const plugins: FrontendPlugin[] = [{ id: 'engineer-app', pages: { day: Day } }]

    expect(pageFor('engineer-app.day', plugins)).toBe(Day)
    expect(pageFor('engineer-app.week', plugins)).toBeNull()
    expect(pageFor('engineer-app.constructor', plugins)).toBeNull()
    expect(pageFor('reachability.day', plugins)).toBeNull()
  })
})

describe('slot', () => {
  it('draws only plugins that the kernel enabled and that have a frontend', () => {
    const html = render(<Slot name="map-layer" />, kernel, [layer('reachability'), layer('emergency-stress'), layer('lunch-break')])

    expect(html).toContain('reachability on p1 at 600')
    expect(html).not.toContain('emergency-stress')
    expect(html).not.toContain('lunch-break')
  })

  it('is empty without the kernel', () => {
    expect(render(<Slot name="map-layer" />, KERNEL_OFF, [layer('reachability')])).toBe('')
    expect(renderToString(<Slot name="map-layer" />)).toBe('')
  })

  it('keeps drawing the other plugins when one of them fails on the server render (Suspense part)', () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const everyone = kernelOf({
      state: 'on',
      plugins: statuses.map((status) => ({ ...status, enabled: true, manifest: { ...status.manifest, frontend: true } })),
    })
    const broken: FrontendPlugin = {
      id: 'lunch-break',
      slots: {
        'map-layer': () => {
          throw new Error('broken plugin')
        },
      },
    }

    const html = render(<Slot name="map-layer" />, everyone, [layer('reachability'), broken, layer('emergency-stress')])

    expect(html).toContain('reachability on p1')
    expect(html).toContain('emergency-stress on p1')
  })
})

describe('plugin tools', () => {
  function tool(id: string, workspaces: Tool['workspaces']): Tool {
    return { id, icon: id, title: id, workspaces, cursor: 'crosshair' }
  }

  it('join the registered tools of the workspace when their plugin is enabled', () => {
    const unregister = registerTool(tool('select', ['planning', 'day']))
    const plugins: FrontendPlugin[] = [
      { id: 'reachability', tools: [tool('reachability.zone', ['planning', 'day']), tool('reachability.day-only', ['day'])] },
      { id: 'emergency-stress', tools: [tool('emergency-stress.probe', ['planning'])] },
    ]
    const Ids = () => <>{useTools('planning').map((found) => found.id).join(' ')}</>

    const html = render(<Ids />, kernel, plugins)
    unregister()

    expect(html).toBe('select reachability.zone')
  })
})
