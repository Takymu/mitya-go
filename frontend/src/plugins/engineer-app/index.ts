import type { FrontendPlugin } from '../../slots/types'
import { EngineerDayPage } from './EngineerDayPage'

const plugin: FrontendPlugin = {
  id: 'engineer-app',
  pages: { day: EngineerDayPage },
}

export default plugin
