import type { FrontendPlugin } from '../../slots/types'
import { StressSection } from './StressSection'

const plugin: FrontendPlugin = {
  id: 'emergency-stress',
  slots: { analysis: StressSection },
}

export default plugin
