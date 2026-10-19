import { useState } from 'react'

import { EngineerColorContext } from './colors'
import { api } from './api'
import { Comparison } from './components/Comparison'
import { KpiStrip } from './components/KpiStrip'
import { MapWorkspace } from './components/MapWorkspace'
import { PlanControl, DEFAULT_PARAMS, type PlanParamsUi } from './components/PlanControl'
import { PlanStorage } from './components/PlanStorage'
import { RatingSummary } from './components/RatingSummary'
import { EventReviewSchedule } from './components/ReviewSchedule'
import { Schedule } from './components/Schedule'
import { SwitchConfirm } from './components/SwitchConfirm'
import { Toasts } from './components/Toasts'
import { Topbar } from './components/Topbar'
import { VariantBar } from './components/VariantBar'
import { VariantSchedule } from './components/VariantSchedule'
import { emptyKpi } from './derive'
import { useComparedPlans } from './useComparedPlans'
import { useDaySimulation } from './useDaySimulation'
import { useEventApply } from './useEventApply'
import { useEventReview } from './useEventReview'
import { useLiveRun } from './useLiveRun'
import { useMapInteraction } from './useMapInteraction'
import { useNavigation } from './useNavigation'
import { usePlanChanges } from './usePlanChanges'
import { usePlanEdits } from './usePlanEdits'
import { usePlanLoading } from './usePlanLoading'
import { usePlanState } from './usePlanState'
import { usePlanningRequests } from './usePlanningRequests'
import { useRequiredOrders } from './useRequiredOrders'
import { useRoads } from './useRoads'
import { useSavedPlans } from './useSavedPlans'
import { useScenarioBaseline } from './useScenarioBaseline'
import { useScenarioCatalog } from './useScenarioCatalog'
import { useVariantChoice } from './useVariantChoice'
import { useVariantDetails } from './useVariantDetails'
import { useVariantOptions } from './useVariantOptions'
import { useVariantPreviews } from './useVariantPreviews'
import { useWorkspaceView } from './useWorkspaceView'

export default function App() {
  const [error, setError] = useState<string | null>(null)
  const catalog = useScenarioCatalog(setError)
  const { scenarioId } = catalog
  const [required, toggleRequired] = useRequiredOrders(scenarioId)
  const [params, setParams] = useState<PlanParamsUi>(DEFAULT_PARAMS)
  const scenarioBaseline = useScenarioBaseline(scenarioId, params.engineerCount, catalog.scenarioVersion, params.variableDuration, params.startMode)

  const state = usePlanState()
  const { preview, initial, plan, scenario, undoPlanId, undoAt, editNotice, setEditNotice, operationalClock, history, variants, mine } = state
  const map = useMapInteraction()
  const previews = useVariantPreviews(plan?.id ?? null)
  const { hoverVariant, setHoverVariant, variantPlans, setVariantPlans, hovered } = previews
  const details = useVariantDetails(variantPlans, setVariantPlans)
  const { tab, setTab, mapMode, setMapMode, switchMapMode, switchTab, goToOrder, compareVariant } = useNavigation({ map, details })
  const eventReview = useEventReview()
  const { review } = eventReview
  const requests = usePlanningRequests()
  const { job } = requests
  const live = useLiveRun(job)
  const { liveRoutes } = live

  const reviewPlan = review?.record.after ?? null
  const { roadsFor, resetRoads } = useRoads(reviewPlan ?? plan, variantPlans)

  const compareTarget = review ? eventReview.shownId : hoverVariant ?? plan?.id ?? null
  const compared = useComparedPlans({ tab, targetId: compareTarget, plan, onError: setError })

  const { showPlan, accept, stopRun, run } = usePlanLoading({ state, catalog, params, setParams, required, map, previews, requests, live, compared, resetRoads, setTab, setMapMode, setError })
  const applyEvent = useEventApply({ state, previews, requests, eventReview, setError })
  const { sim, simTouched, resetToInitial } = useDaySimulation({ state, applyEvent, eventReview, run, job })
  const { editing, assign, undo, changeSettings } = usePlanEdits({ state, showPlan, map, previews, job, review, setError })
  const { copyPlan, saveCurrent, openSaved, removeSaved } = useSavedPlans({ state, accept, showPlan, map, previews, setError })
  const { selecting, pendingSwitch, setPendingSwitch, requestVariant, confirmSwitch } = useVariantChoice({ state, showPlan, map, previews, simTouched, setError })

  const { last, changed, reviewChanged, unavailable, scheduleChanged } = usePlanChanges({ history, review, hovered, plan })
  const view = useWorkspaceView({ state, scenarioId, params, tab, mapMode, map, previews, live, job, review, reviewPlan, roadsFor, last, sim, simTouched, editing })
  const { displayPlan, mapScenario, busy, workspaceScenario, colorOf, kpiView, kpiBefore, now, nowLabel } = view
  const { barVariants, detailOptions, currentTitle } = useVariantOptions({ variants, mine, plan, details, review, job })

  const selectedOrder = map.selectedOrder
  const selectedEngineer = map.selectedEngineer

  const showEmptyCompare = tab === 'compare' && !compared.shown
  const showMapLoading = tab === 'map' && !mapScenario

  return (
    <EngineerColorContext.Provider value={colorOf}>
      <div className="app">
        <Topbar
          scenarios={catalog.scenarios}
          scenarioId={scenarioId}
          onScenario={catalog.setScenarioId}
          onUpload={catalog.upload}
          uploading={catalog.uploading}
          uploadProgress={catalog.uploadProgress}
          onCancelUpload={catalog.cancelUpload}
          plan={plan}
          busy={busy}
          tab={tab}
          onTab={switchTab}
          lockedTabs={!plan}
          simNeedsDecision={review !== null && tab !== 'map'}
          canUndo={Boolean(undoPlanId) && !review && operationalClock.current === undoAt}
          onUndo={() => void undo()}
        />

        <KpiStrip
          view={kpiView ?? emptyKpi(preview, params.engineerCount)}
          empty={!kpiView}
          live={Boolean(live.liveProgress)}
          before={kpiBefore}
          baseline={history.length || review ? null : initial?.baseline.metrics ?? scenarioBaseline}
        />
        {plan?.params.objective === 'rating_priority' && <RatingSummary plan={plan} />}

        <Toasts
          error={error}
          notice={editNotice}
          canRetry={!catalog.scenarios.length}
          onRetry={catalog.reload}
          onCloseError={() => setError(null)}
          onCloseNotice={() => setEditNotice(null)}
        />

        <main className={`main tab-${tab}`}>
          {tab === 'map' && workspaceScenario && (
            <MapWorkspace
              view={view}
              map={map}
              sim={sim}
              workspaceScenario={workspaceScenario}
              plan={plan}
              scenario={scenario}
              review={review}
              job={job}
              last={last}
              changed={changed}
              reviewChanged={reviewChanged}
              unavailable={unavailable}
              liveRoutes={liveRoutes}
              required={required}
              roadsFor={roadsFor}
              onToggleRequired={toggleRequired}
              onReset={resetToInitial}
              onChange={changeSettings}
              onAssign={assign}
              onGoToOrder={goToOrder}
              onSwitchMapMode={switchMapMode}
            />
          )}
          {showMapLoading && (
            <div className="loading-screen">
              <span className="spinner lg" />
            </div>
          )}

          {tab === 'schedule' && plan && scenario && (
            <Schedule
              scenario={review?.scenario ?? scenario}
              plan={displayPlan ?? plan}
              now={now}
              nowLabel={nowLabel}
              selectedOrder={selectedOrder}
              selectedEngineer={selectedEngineer}
              changed={scheduleChanged}
              unavailable={unavailable}
              busy={busy}
              previewing={hovered !== null || review !== null}
              onSelectOrder={map.selectOrder}
              onGoToOrder={goToOrder}
              onSelectEngineer={map.selectEngineer}
              onAssign={assign}
            />
          )}

          {tab === 'compare' && compared.shown && (
            <div className="compare-page">
              <Comparison matched={compared.shown} />
            </div>
          )}
          {showEmptyCompare && (
            <div className="loading-screen">
              <span className="spinner lg" />
            </div>
          )}

          {review && eventReview.details && <EventReviewSchedule review={review} onClose={() => eventReview.setDetails(false)} />}

          {plan && scenario && !review && details.otherId && (
            <VariantSchedule
              scenario={scenario}
              current={plan}
              currentTitle={currentTitle}
              options={detailOptions}
              otherId={details.otherId}
              other={details.other}
              onPick={details.open}
              onClose={details.close}
            />
          )}

          <div className="bar-slot">
            {pendingSwitch && <SwitchConfirm clock={sim.clock} onConfirm={confirmSwitch} onCancel={() => setPendingSwitch(null)} />}
            <VariantBar
              job={job}
              variants={barVariants}
              mine={mine}
              review={review}
              tools={
                <PlanStorage
                  canSave={!busy && Boolean(plan)}
                  onCopy={!plan || mine || variants.length === 0 ? null : copyPlan}
                  onSave={saveCurrent}
                  onList={() => api.savedPlans(scenarioId)}
                  onLoad={openSaved}
                  onDelete={removeSaved}
                />
              }
              planControl={
                <PlanControl
                  brief={catalog.scenarios.find((item) => item.id === scenarioId)}
                  params={params}
                  onParams={setParams}
                  plan={plan}
                  busy={busy}
                  onPlan={run}
                  onContinue={plan && simTouched ? () => void run(true) : undefined}
                />
              }
              currentPlanId={plan?.id ?? null}
              hovered={hoverVariant}
              onHover={setHoverVariant}
              onSelect={requestVariant}
              locked={sim.playing}
              selecting={selecting}
              watching={live.watching}
              onWatch={live.watchVariant}
              onPeek={live.setPeekKey}
              onReviewDetails={() => eventReview.setDetails(true)}
              onCompare={compareVariant}
              onCancel={stopRun}
              comparing={details.otherId}
              scheduleOpen={tab === 'schedule' && !details.otherId}
              onToggleSchedule={() => switchTab(tab === 'schedule' ? 'map' : 'schedule')}
            />
          </div>
        </main>
      </div>
    </EngineerColorContext.Provider>
  )
}
