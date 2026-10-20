import { lazy } from 'react'
import { tr } from '../../i18n/i18n'
import type { FrontendPlugin } from '../../slots/types'
import type { Tool } from '../../tools/registry'
import { ZONE_TOOL } from './reachability'

const ReachabilityLayer = lazy(() => import('./ReachabilityLayer'))

const zoneTool: Tool = {
  id: ZONE_TOOL,
  icon: (
    <svg viewBox="0 0 18 18" width="18" height="18" aria-hidden>
      <path d="M9 2.5c3.6 0 6.5 2.4 6.5 5.6S13 15.5 9 15.5 2.5 12 2.5 8.6 5.4 2.5 9 2.5Z" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2.4 2" />
      <circle cx="9" cy="9" r="1.8" fill="currentColor" />
    </svg>
  ),
  get title() {
    return tr('ui.time.zone')
  },
  hotkey: 'KeyZ',
  workspaces: ['planning', 'day'],
  cursor: '',
}

const plugin: FrontendPlugin = {
  id: 'reachability',
  slots: { 'map-layer': ReachabilityLayer },
  tools: [zoneTool],
}

export default plugin
