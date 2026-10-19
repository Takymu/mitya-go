import { SimulationBar } from '../components/Simulation'
import { useEditor } from '../shell/editor-context'

export function DayBar() {
  const { sim, review, actions } = useEditor()

  const reset = () => {
    review?.decide(false)
    void actions.planDay()
  }

  return <SimulationBar sim={sim} onReset={reset} />
}
