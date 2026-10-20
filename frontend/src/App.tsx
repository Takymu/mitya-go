import { useCallback, useEffect, useMemo, useState } from 'react'

import { api } from './api'
import { EngineerColorContext } from './colors'
import { useUndoCommand } from './commands/undo'
import { DEFAULT_PARAMS, type PlanParamsUi } from './components/PlanControl'
import { EventReviewSchedule } from './components/ReviewSchedule'
import { SwitchConfirm } from './components/SwitchConfirm'
import { Toasts } from './components/Toasts'
import { I18nProvider } from './i18n/I18nProvider'
import { tr } from './i18n/i18n'
import { useKernel } from './kernel/useKernel'
import { useDayTags } from './lists/use-day-tags'
import { useCursorStates } from './map/useCursorStates'
import { stripStatus } from './plan-session'
import { EditorContext, type AnalysisPair, type EditorActions, type EditorContextValue, type OpenDialog } from './shell/editor-context'
import { EditorShell } from './shell/EditorShell'
import { usePanelLayout } from './shell/usePanelLayout'
import { planOfDay, selectionOf, useEditorUrl } from './shell/useEditorUrl'
import { useServerDictionaries } from './shell/useServerDictionaries'
import { SlotContextProvider } from './slots/Slot'
import type { SlotProps } from './slots/types'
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
import { useScenarioCatalog } from './useScenarioCatalog'
import { useVariantChoice } from './useVariantChoice'
import { useVariantPreviews } from './useVariantPreviews'
import { useWorkspaceView } from './useWorkspaceView'

export default function App() {
  const [error, setError] = useState<string | null>(null)
  const catalog = useScenarioCatalog(setError)
  const { scenarioId } = catalog
  const [required, toggleRequired] = useRequiredOrders(scenarioId)
  const [params, setParams] = useState<PlanParamsUi>(DEFAULT_PARAMS)

  const state = usePlanState()
  const { preview, plan, scenario, undoPlanId, undoAt, editNotice, setEditNotice, operationalClock, history, variants, mine } = state
  const map = useMapInteraction()
  const previews = useVariantPreviews(plan?.id ?? null)
  const { hoverVariant, setHoverVariant, hovered } = previews
  const nav = useNavigation(plan !== null)
  const { workspace, setWorkspace, tab, mapMode } = nav
  const eventReview = useEventReview()
  const { review } = eventReview
  const requests = usePlanningRequests()
  const { job } = requests
  const live = useLiveRun(job)

  const reviewPlan = review?.record.after ?? null
  const { roadsFor, resetRoads } = useRoads(reviewPlan ?? plan, previews.variantPlans)
  const [analysisPair, setAnalysisPair] = useState<AnalysisPair>({ a: null, b: null })
  useEffect(() => setAnalysisPair({ a: null, b: null }), [scenarioId, state.initial])
  const compareTarget = analysisPair.b ?? (review ? eventReview.shownId : hoverVariant ?? plan?.id ?? null)
  const compared = useComparedPlans({ tab, targetId: compareTarget, plan, onError: setError })

  const { showPlan, accept, stopRun, run } = usePlanLoading({ state, catalog, params, setParams, required, map, previews, requests, live, compared, resetRoads, setError })
  const applyEvent = useEventApply({ state, previews, requests, eventReview, setError })
  const { sim, simTouched } = useDaySimulation({ state, applyEvent, eventReview, run, job })
  const { editing, assign, undo, changeSettings } = usePlanEdits({ state, showPlan, map, previews, setError })
  const { copyPlan, saveCurrent, openSaved, removeSaved } = useSavedPlans({ state, accept, showPlan, map, previews, setError })
  const { pendingSwitch, setPendingSwitch, requestVariant, confirmSwitch } = useVariantChoice({ state, showPlan, map, previews, simTouched, setError })

  const changes = usePlanChanges({ history, review, hovered, plan })
  const view = useWorkspaceView({ state, scenarioId, params, tab, mapMode, map, previews, live, job, review, reviewPlan, roadsFor, last: changes.last, sim, simTouched, editing })
  const { busy, colorOf, now } = view

  const [cursorAt, setAt] = useState<number | null>(null)
  const at = workspace === 'day' && simTouched ? Math.floor(sim.clock) : cursorAt
  const cursor = useCursorStates(at)
  const selection = useMemo(() => selectionOf(map.selectedOrder, map.selectedEngineer), [map.selectedOrder, map.selectedEngineer])
  const kernel = useKernel(plan?.id ?? null)
  const tags = useDayTags(scenarioId, kernel)
  const routeCanUndo = Boolean(undoPlanId) && !review && operationalClock.current === undoAt
  useUndoCommand({ tags, routeUndo: undo, routeEnabled: routeCanUndo, busy })
  const server = useServerDictionaries(kernel.state, plan?.id ?? null)
  const panels = usePanelLayout(workspace)
  const [openDialog, setOpenDialog] = useState<OpenDialog | null>(null)
  const closeDialog = useCallback(() => setOpenDialog(null), [])

  const openPlan = useCallback(
    async (id: string) => {
      try {
        accept(await planOfDay(api.getPlan, id, scenarioId))
      } catch (e) {
        setError(tr('ui.shell.error.open', { reason: stripStatus((e as Error).message) }))
      }
    },
    [accept, scenarioId],
  )

  useEditorUrl({
    days: catalog.scenarios,
    dayId: scenarioId,
    setDay: catalog.setScenarioId,
    planId: plan?.id ?? null,
    selection,
    at: cursorAt,
    openPlan,
    focusOrder: map.focusOrder,
    selectEngineer: map.selectEngineer,
    setAt,
  })

  const actions: EditorActions = {
    planDay: (preset) => run(false, preset),
    continueDay: () => run(true),
    cancelRun: stopRun,
    openPlan,
    selectForExecution: requestVariant,
    assign,
    unassign: (orderId) => assign(orderId, null, 'best'),
    togglePinned: toggleRequired,
    changeSettings,
    undo,
    save: (name) => saveCurrent(name ?? mine?.title ?? plan?.id ?? scenarioId),
    saveCopy: async (name) => {
      copyPlan()
      await saveCurrent(name)
    },
    listSaved: () => api.savedPlans(scenarioId),
    openSaved,
    removeSaved,
    exportUrl: (format) => (plan && format === 'json' ? api.exportUrl(plan.id) : null),
    compare: (a, b) => {
      setAnalysisPair({ a, b })
      setWorkspace('analysis')
    },
  }

  const editor: EditorContextValue = {
    workspace,
    setWorkspace,
    days: catalog.scenarios,
    dayId: scenarioId,
    setDay: (id) => {
      setWorkspace('planning')
      catalog.setScenarioId(id)
    },
    upload: catalog.upload,
    uploading: catalog.uploading ? { progress: catalog.uploadProgress, cancel: catalog.cancelUpload } : null,
    plan,
    scenario,
    preview,
    busy,
    job,
    now,
    variants,
    mine,
    hoverPlan: hoverVariant,
    setHoverPlan: setHoverVariant,
    params,
    setParams,
    canUndo: routeCanUndo,
    selection,
    selectOrder: map.selectOrder,
    selectEngineer: map.selectEngineer,
    focusOrder: map.focusOrder,
    at,
    setAt,
    cursor,
    sim,
    simTouched,
    review,
    openReviewDetails: () => eventReview.setDetails(true),
    actions,
    dialogs: { open: openDialog, openDialog: (name, arg) => setOpenDialog({ name, arg }), close: closeDialog },
    analysisPair,
    setAnalysisPair,
    kernel,
    tags,
    panels,
    view,
    map,
    changes,
    live,
    compared,
    required,
  }

  const slotProps = useMemo<SlotProps>(
    () => ({ dayId: scenarioId, planId: plan?.id ?? null, planVersion: null, selection, at, workspace }),
    [scenarioId, plan?.id, selection, at, workspace],
  )

  return (
    <I18nProvider server={server}>
      <SlotContextProvider value={slotProps} kernel={kernel}>
        <EditorContext.Provider value={editor}>
          <EngineerColorContext.Provider value={colorOf}>
            <EditorShell>{review && eventReview.details && <EventReviewSchedule review={review} onClose={() => eventReview.setDetails(false)} />}</EditorShell>
            <Toasts
              error={error}
              notice={editNotice}
              canRetry={!catalog.scenarios.length}
              onRetry={catalog.reload}
              onCloseError={() => setError(null)}
              onCloseNotice={() => setEditNotice(null)}
            />
            {pendingSwitch && (
              <div className="sh-confirm">
                <SwitchConfirm clock={sim.clock} onConfirm={confirmSwitch} onCancel={() => setPendingSwitch(null)} />
              </div>
            )}
          </EngineerColorContext.Provider>
        </EditorContext.Provider>
      </SlotContextProvider>
    </I18nProvider>
  )
}
