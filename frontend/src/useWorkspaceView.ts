import { useMemo } from 'react'

import type { LegScope } from './api'
import { colorResolver } from './colors'
import type { PlanParamsUi } from './components/PlanControl'
import { useSimulationView } from './components/Simulation'
import type { EventRecord, EventReview } from './derive'
import { dimmedEngineerIds } from './engineer-filter'
import { withRoads } from './geo'
import { currentKpi } from './plan-session'
import type { Simulation } from './sim'
import { hhmm } from './time'
import type { MapMode, Plan, PlanGeometry, RunningJob, Scenario, Tab } from './types'
import type { KernelDisplay } from './data/kernel-display'
import type { useLiveRun } from './useLiveRun'
import type { useMapInteraction } from './useMapInteraction'
import type { PlanState } from './usePlanState'
import { useRoadLegs } from './useRoadLegs'
import type { useVariantPreviews } from './useVariantPreviews'

export type WorkspaceView = ReturnType<typeof useWorkspaceView>

interface WorkspaceViewInput {
  state: PlanState
  scenarioId: string
  params: PlanParamsUi
  tab: Tab
  mapMode: MapMode
  map: ReturnType<typeof useMapInteraction>
  previews: ReturnType<typeof useVariantPreviews>
  live: ReturnType<typeof useLiveRun>
  job: RunningJob | null
  review: EventReview | null
  reviewPlan: Plan | null
  roadsFor: (plan: Plan | null) => PlanGeometry | null
  last: EventRecord | null
  sim: Simulation
  simTouched: boolean
  editing: boolean
  display: KernelDisplay | null
  dayScenario: Scenario | null
}

export function useWorkspaceView({
  state,
  scenarioId,
  params,
  tab,
  mapMode,
  map,
  previews,
  live,
  job,
  review,
  reviewPlan,
  roadsFor,
  last,
  sim,
  simTouched,
  editing,
  display,
  dayScenario,
}: WorkspaceViewInput) {
  const { preview, plan, scenario } = state
  const { hovered, hoveredRoutes } = previews
  const { liveRoutes } = live

  const legScope = useMemo<LegScope | null>(() => {
    if (liveRoutes) {
      if (job?.kind === 'plan') {
        return { scenarioId, engineerCount: params.engineerCount }
      }
      return plan ? { planId: plan.id } : null
    }
    return (hoveredRoutes || map.candidate) && plan ? { planId: plan.id } : null
  }, [liveRoutes, hoveredRoutes, map.candidate, job?.kind, scenarioId, params.engineerCount, plan?.id])
  const shownRoutes = liveRoutes ?? hoveredRoutes
  const roadLegs = useRoadLegs(legScope, shownRoutes ?? map.candidate?.routes ?? null)
  const shownDisplay = previews.operationDisplay ?? display
  const displayPlan = shownDisplay?.plan ?? reviewPlan ?? hovered ?? plan

  const mapScenario = shownDisplay?.scenario ?? dayScenario ?? review?.scenario ?? scenario ?? preview
  const busy = job !== null || sim.busy || editing
  const activeMapMode: MapMode = plan && scenario ? mapMode : 'plan'
  const simMode = tab === 'map' && activeMapMode === 'sim'
  const workspaceScenario = simMode ? review?.scenario ?? scenario : mapScenario
  const colorScenario = map.colorMode === 'engineer' ? dayScenario ?? scenario ?? preview ?? workspaceScenario : workspaceScenario
  const colorOf = useMemo(
    () => (colorScenario ? colorResolver(map.colorMode, colorScenario) : () => ''),
    [map.colorMode, colorScenario],
  )
  const workspacePlan = shownDisplay?.plan ?? (simMode ? reviewPlan ?? plan : displayPlan)
  const dimmedEngineers = useMemo(
    () => dimmedEngineerIds(workspaceScenario?.engineers ?? [], map.engineerFilter),
    [workspaceScenario, map.engineerFilter],
  )
  const simView = useSimulationView({ sim, plan: workspacePlan, scenario: workspaceScenario, geometry: withRoads(roadsFor(workspacePlan)), enabled: simMode })
  const simPicking = simMode && (simView.form === 'urgent_order' || simView.form === 'new_order')
  const simMap = simMode
    ? { states: simView.states, clock: sim.clock, group: simView.group, onClearGroup: () => simView.setStatusFilter(null) }
    : null

  const kpiView = currentKpi(live.liveProgress, displayPlan, mapScenario)
  const kpiBefore = (review?.record ?? last)?.diff.metrics_before ?? null

  const now = simTouched ? sim.clock : null
  const nowLabel = `симуляция ${hhmm(Math.floor(sim.clock))}`

  return {
    roadsFor: shownDisplay ? () => shownDisplay.geometry : roadsFor,
    shownRoutes,
    roadLegs,
    displayPlan,
    mapScenario,
    busy,
    simMode,
    workspaceScenario,
    colorOf,
    workspacePlan,
    dimmedEngineers,
    simView,
    simPicking,
    simMap,
    kpiView,
    kpiBefore,
    now,
    nowLabel,
  }
}
