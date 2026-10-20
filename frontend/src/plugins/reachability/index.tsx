import { lazy } from 'react'
import { Radar } from 'lucide-react'
import { tr } from '../../i18n/i18n'
import type { FrontendPlugin } from '../../slots/types'
import type { Tool } from '../../tools/registry'
import { ZONE_TOOL } from './reachability'

const ReachabilityLayer = lazy(() => import('./ReachabilityLayer'))

const zoneTool: Tool = {
  id: ZONE_TOOL,
  icon: <Radar size="var(--icon-l)" strokeWidth="var(--line-2)" aria-hidden="true" />,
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
