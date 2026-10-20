import type { FrontendPlugin } from '../../slots/types'
import { EngineerLinkSection } from './EngineerLinkSection'

const plugin: FrontendPlugin = {
  id: 'engineer-link',
  slots: { 'engineer-card': EngineerLinkSection },
}

export default plugin
