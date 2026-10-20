import type { FrontendPlugin } from '../../slots/types'
import { RecoveryPanel } from './RecoveryPanel'

const plugin: FrontendPlugin = {
  id: 'recommendations',
  panels: [{ id: 'recovery', title: 'ui.recovery.tab', Component: RecoveryPanel, workspaces: ['planning'] }],
}

export default plugin
