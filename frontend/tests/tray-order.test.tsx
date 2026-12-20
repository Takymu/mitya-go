import { renderToString } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { StatusTray } from '../src/analysis/StatusTray'
import { kernelDisplay } from '../src/data/kernel-display'
import { fixture } from '../src/data/fixture-transport'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'

const display = kernelDisplay(fixture('kernel.plan'), fixture('kernel.paths'))!

function tray(): string {
  const editor = {
    plan: display.plan,
    scenario: display.scenario,
    sim: { events: [] },
    workspace: 'planning',
    setWorkspace: () => undefined,
  } as unknown as EditorContextValue

  return renderToString(
    <EditorContext.Provider value={editor}>
      <StatusTray />
    </EditorContext.Provider>,
  )
}

describe('status tray order', () => {
  it('shows emergencies, orders, engineers and kilometres in that order', () => {
    const html = tray()

    expect(html.indexOf('аварии 1/1')).toBeLessThan(html.indexOf('заявки 10/11'))
    expect(html.indexOf('заявки 10/11')).toBeLessThan(html.indexOf('инженеры 3/'))
    expect(html.indexOf('инженеры 3/')).toBeLessThan(html.indexOf('км'))
  })

  it('opens the tooltip details with emergencies before orders', () => {
    const html = tray()

    expect(html.indexOf('Аварии в плане')).toBeLessThan(html.indexOf('Заявки в плане'))
  })
})
