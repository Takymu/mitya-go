import { WORKSPACES, type Workspace } from './shell/editor-context'
import type { MapMode, Tab } from './types'
import { useStoredChoice } from './useStoredChoice'

export function useNavigation(canAnalyze: boolean) {
  const [stored, setWorkspace] = useStoredChoice<Workspace>('workspace', WORKSPACES, 'planning')
  const workspace = stored === 'analysis' && !canAnalyze ? 'planning' : stored
  const tab: Tab = workspace === 'analysis' ? 'compare' : 'map'
  const mapMode: MapMode = workspace === 'day' ? 'sim' : 'plan'

  return { workspace, setWorkspace, tab, mapMode }
}
