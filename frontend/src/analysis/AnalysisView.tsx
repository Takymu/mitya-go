import { Comparison } from '../components/Comparison'
import { KpiStrip } from '../components/KpiStrip'
import { useEditor } from '../shell/editor-context'
import './analysis.css'

export function AnalysisView() {
  const { view, live, compared } = useEditor()

  return (
    <div className="an-view">
      {view.kpiView && <KpiStrip view={view.kpiView} live={Boolean(live.liveProgress)} before={view.kpiBefore} baseline={null} />}
      {compared.shown && <Comparison matched={compared.shown} />}
    </div>
  )
}
