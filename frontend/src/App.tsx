import { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'

import { api } from './api'
import { EngineerColorContext, EngineerHoverContext, EngineerSelectionContext } from './colors'
import { useUndoCommand } from './commands/undo'
import { useCommand } from './commands/registry'
import { DataContext, useDayView, useKernelPlan, useKernelPaths, usePlanTree, useSettingsView } from './data/hooks'
import { kernelDisplay, kernelScenario } from './data/kernel-display'
import { useEdit } from './data/useEdit'
import { useKernelPlanning } from './data/useKernelPlanning'
import { DEFAULT_PARAMS, type PlanParamsUi } from './components/PlanControl'
import { EventReviewSchedule } from './components/ReviewSchedule'
import { selectDriftPlan, useKernelClock } from './day/kernel-commands'
import { FAILED, messageOf } from './data/store'
import { SwitchConfirm } from './components/SwitchConfirm'
import { Toasts } from './components/Toasts'
import { useKernelAssign } from './data/useKernelAssign'
import { I18nProvider, useT } from './i18n/I18nProvider'
import { currentLang, tr } from './i18n/i18n'
import { downloadText } from './file/project-files'
import { exportPlanReport, KernelError } from './kernel/client'
import { useKernel } from './kernel/useKernel'
import { useDayTags } from './lists/use-day-tags'
import { useCursorStates } from './map/useCursorStates'
import { stripStatus } from './plan-session'
import { RECOVERY_TAB, requestRecoveryTab } from './plugins/recommendations/affected'
import { EditorContext, type AnalysisPair, type EditorActions, type EditorContextValue, type OpenDialog } from './shell/editor-context'
import { EditorShell } from './shell/EditorShell'
import { usePanelLayout } from './shell/usePanelLayout'
import { planOfDay, selectionOf, useEditorUrl } from './shell/useEditorUrl'
import { useServerDictionaries } from './shell/useServerDictionaries'
import { currentUrlState } from './state/useUrlState'
import { SlotContextProvider } from './slots/Slot'
import { activePlugins } from './slots/registry'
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
import { kernelDayIds, kernelPlanDay } from './tree/project-tree'
import type { ScenarioBrief } from './types'

export default function App() {
  const t = useT()
  const [error, setError] = useState<string | null>(null)
  const tree = usePlanTree()
  const kernelDays = useMemo(() => kernelDayIds(tree.data), [tree.data])
  const catalog = useScenarioCatalog(setError, (id) => kernelDays.has(id))
  const { scenarioId } = catalog
  const [required, toggleRequired] = useRequiredOrders(scenarioId)
  const [params, setParams] = useState<PlanParamsUi>(DEFAULT_PARAMS)

  const state = usePlanState()
  const { preview, plan, scenario, undoPlanId, undoAt, editNotice, setEditNotice, operationalClock, history, variants, mine } = state
  const kernelDayActive = kernelDays.has(scenarioId)
  const [kernelPlanId, setKernelPlanId] = useState<string | null>(null)
  const scenarioRef = useRef(scenarioId)
  useEffect(() => {
    if (scenarioRef.current !== scenarioId) {
      scenarioRef.current = scenarioId
      setKernelPlanId((id) => kernelPlanDay(tree.data, id) === scenarioId ? id : null)
    }
  }, [scenarioId])
  const kernelDayId = kernelDayActive ? scenarioId : kernelPlanDay(tree.data, kernelPlanId)
  const kernelPlanView = useKernelPlan(kernelDayId, kernelPlanId)
  const kernelDayPlanView = useKernelPlan(kernelDayId, null)
  const kernelPaths = useKernelPaths(kernelDayId, kernelPlanId)
  const display = useMemo(() => (kernelPlanId === null || kernelPlanView.data?.plan?.id !== kernelPlanId ? null : kernelDisplay(kernelPlanView.data, kernelPaths.data)), [kernelPlanId, kernelPlanView.data, kernelPaths.data])
  const dayScenario = useMemo(() => (kernelDayPlanView.data === null ? null : kernelScenario(kernelDayPlanView.data)), [kernelDayPlanView.data])
  const activePlanId = kernelDayId !== null ? kernelPlanId : plan?.id ?? null
  const kernelPlan = display === null ? null : kernelPlanView.data?.plan ?? null
  const kernelDayView = useDayView(kernelDayId, null)
  const kernelClock = kernelDayView.data === null ? null : kernelDayView.data.clock_s / 60
  const map = useMapInteraction()
  const previews = useVariantPreviews(plan?.id ?? null, kernelPlanView.data)
  const { hoverVariant, setHoverVariant, hovered } = previews
  const [analysisPair, setAnalysisPair] = useState<AnalysisPair>({ a: null, b: null })
  const nav = useNavigation(activePlanId !== null || analysisPair.b !== null)
  const { workspace, setWorkspace, tab, mapMode } = nav
  const eventReview = useEventReview()
  const { review } = eventReview
  const [reviewRecoveryOpen, setReviewRecoveryOpen] = useState(false)
  useEffect(() => {
    if (workspace !== 'planning' || review === null) {
      setReviewRecoveryOpen(false)
    }
  }, [workspace, review === null])
  const requests = usePlanningRequests()
  const { job } = requests
  const live = useLiveRun(job)

  const reviewPlan = review?.record.after ?? null
  const { roadsFor, resetRoads } = useRoads(display ? null : reviewPlan ?? plan, display ? {} : previews.variantPlans)
  useEffect(() => setAnalysisPair({ a: null, b: null }), [scenarioId, state.initial])
  const compareTarget = analysisPair.b ?? (review ? eventReview.shownId : hoverVariant ?? activePlanId)
  const compared = useComparedPlans({ tab, targetId: compareTarget, dayId: kernelDayId ?? scenarioId, kernelDay: kernelDayId !== null, plan, onError: setError })

  const [urlRestored, setUrlRestored] = useState(false)
  const [restoreCurrent, setRestoreCurrent] = useState(() => currentUrlState().day === null && currentUrlState().plan === null)
  const { showPlan, accept, stopRun, run } = usePlanLoading({ state, restoreCurrent: urlRestored && restoreCurrent, enabled: !kernelDayActive, catalog, params, setParams, required, map, previews, requests, live, compared, resetRoads, setError })
  const applyEvent = useEventApply({ state, previews, requests, eventReview, setError, kernel: { dayId: kernelDayId, view: kernelPlanView.data, display, onAccepted: (id) => openKernelPlan(id, kernelDayId) } })
  const kernel = useKernel(activePlanId)
  const tags = useDayTags(kernelDayId, kernel)
  const edit = useEdit(kernelDayId === null || activePlanId === null ? undefined : { day_id: kernelDayId, plan_id: activePlanId })
  const kernelUndo = useCallback(
    async () => {
      if (tags.lastEditSeq !== null && tags.lastEditSeq > (kernelPlanView.data?.undo?.seq ?? 0)) {
        await tags.undo()
        return
      }
      await edit.run({ name: 'kernel.undo' })
    },
    [edit, tags, kernelPlanView.data?.undo?.seq],
  )
  const kernelOwned = activePlanId !== null && kernelDayId !== null
  const recoveryTargetId = review?.chosen ?? activePlanId
  const recoveryDayId = kernelPlanDay(tree.data, recoveryTargetId)
  const recoveryAvailable = recoveryDayId !== null && recoveryDayId === kernelDayId && activePlugins(kernel).some((plugin) =>
    plugin.panels?.some((panel) => `${plugin.id}.${panel.id}` === RECOVERY_TAB && (panel.workspaces === undefined || panel.workspaces.includes('planning'))),
  )
  const recoveryPlanId = reviewRecoveryOpen && workspace === 'planning' && review !== null && recoveryAvailable ? review.chosen : null
  const kernelReady = kernelOwned && kernelPlanView.state === 'ready'
  const kernelAvailable = kernelPlanView.data?.undo != null || tags.lastEditSeq !== null
  const dayClock = useKernelClock(kernelDayId, kernel)
  const shownPlan = kernelDayId === null ? plan : display?.plan ?? null
  const shownScenario = kernelDayId === null ? scenario : display?.scenario ?? dayScenario
  const { sim, simTouched } = useDaySimulation({ state, applyEvent, eventReview, run, job, onClock: dayClock, minClock: kernelClock, scenario: shownScenario, plan: shownPlan, kernelDay: kernelDayId !== null })
  const { editing, assign, undo, changeSettings } = usePlanEdits({ state, showPlan, map, previews, setError })
  const assignRoute = useKernelAssign(assign)
  const { copyPlan, saveCurrent, openSaved, removeSaved } = useSavedPlans({ state, accept, showPlan, map, previews, setError })
  const { pendingSwitch, setPendingSwitch, requestVariant, confirmSwitch } = useVariantChoice({ state, showPlan, map, previews, simTouched, setError })

  const changes = usePlanChanges({ history, review, hovered, plan })
  const decisionDayId = review === null ? null : kernelDayId
  const decisionPlanView = useKernelPlan(decisionDayId, eventReview.shownId)
  const decisionPaths = useKernelPaths(decisionDayId, eventReview.shownId)
  const decisionDisplay = useMemo(() => decisionPlanView.data === null ? null : kernelDisplay(decisionPlanView.data, decisionPaths.data), [decisionPlanView.data, decisionPaths.data])
  const view = useWorkspaceView({ state, scenarioId, params, tab, mapMode, map, previews, live, job, review, reviewPlan, roadsFor, last: changes.last, sim, simTouched, editing, display: decisionDisplay ?? display, dayScenario })
  const { busy, colorOf, now } = view

  const [cursorAt, setAt] = useState<number | null>(null)
  const at = workspace === 'day' && simTouched ? Math.floor(sim.clock) : cursorAt
  const cursor = useCursorStates(at)
  const selection = useMemo(() => selectionOf(map.selectedOrder, map.selectedEngineers), [map.selectedOrder, map.selectedEngineers])
  const routeCanUndo = Boolean(undoPlanId) && !review && operationalClock.current === undoAt
  useUndoCommand({
    tags,
    routeUndo: undo,
    routeEnabled: routeCanUndo,
    busy,
    review: review !== null,
    kernelOwned,
    kernelReady,
    kernelAvailable,
    kernelUndo,
    kernelRedoAvailable: kernelPlanView.data?.redo != null,
    kernelRedo: () => edit.run({ name: 'kernel.redo' }),
  })
  const server = useServerDictionaries(kernel.state, activePlanId)
  const settings = useSettingsView()
  const days = useMemo(
    () => editorDays(catalog.scenarios, tree.data, scenarioId, kernelPlanView.data?.engineers.length ?? 0),
    [catalog.scenarios, tree.data, scenarioId, kernelPlanView.data?.engineers.length],
  )
  const panels = usePanelLayout(workspace)
  const [openDialog, setOpenDialog] = useState<OpenDialog | null>(null)
  const closeDialog = useCallback(() => setOpenDialog(null), [])

  const openKernelPlan = useCallback(
    (id: string, owner: string | null = null) => {
      state.setPlan(null)
      state.setScenario(null)
      state.planRef.current = null
      if (owner !== null && owner !== scenarioId) {
        catalog.setScenarioId(owner)
      }
      setKernelPlanId(id)
    },
    [catalog, state, scenarioId],
  )

  const openPlan = useCallback(
    async (id: string) => {
      const owner = kernelPlanDay(tree.data, id)
      const legacyDay = catalog.scenarios.some((day) => day.id === scenarioId)
      if (owner !== null || kernelDays.has(scenarioId) || !legacyDay) {
        openKernelPlan(id, owner)
        return
      }
      try {
        accept(await planOfDay(api.getPlan, id, scenarioId))
      } catch (e) {
        setError(tr('ui.shell.error.open', { reason: stripStatus((e as Error).message) }))
      }
    },
    [accept, catalog.scenarios, kernelDays, openKernelPlan, scenarioId, tree.data],
  )

  const closePlan = () => {
    if (plan !== null && !variants.some((variant) => variant.plan_id === plan.id) && mine?.planId !== plan.id) {
      state.setMine({ planId: plan.id, title: plan.name ?? undefined, metrics: plan.metrics, draft: false })
    }
    if (activePlanId !== null && analysisPair.b === null) {
      setAnalysisPair({ ...analysisPair, b: activePlanId })
    }
    setRestoreCurrent(false)
    setKernelPlanId(null)
    state.pauseSimulation.current()
    state.setPlan(null)
    state.planRef.current = null
    state.setUndoPlanId(null)
    state.setUndoAt(null)
    setHoverVariant(null)
    map.setCandidate(null)
    setAt(null)
  }
  useCommand({ id: 'file.close-plan', title: t('ui.file.close-plan'), hotkey: 'Ctrl+KeyW', enabled: activePlanId !== null && !busy && review === null, run: closePlan })

  const enabledPlugins = kernel.plugins.filter((status) => status.enabled).map((status) => status.manifest.id)
  const baseParams = kernelPlanView.data?.plan?.params ?? settings.data?.params ?? (enabledPlugins.length > 0 ? { plugins: enabledPlugins, settings: {} } : null)
  const planning = useKernelPlanning({
    dayId: kernelDayId ?? scenarioId,
    enabled: kernelDayActive && kernelDayId !== null,
    base: baseParams,
    currentPlanId: kernelPlan?.id ?? kernelPlanId,
    currentPlanVersion: kernelPlan?.version ?? null,
    onDone: (id, ownerDayId) => openKernelPlan(id, ownerDayId),
  })
  const store = useContext(DataContext)
  const selectForExecution = useCallback(
    async (id: string) => {
      const owner = kernelPlanDay(tree.data, id)
      if (owner === null) {
        requestVariant(id)
        return false
      }
      const target = await store.load('kernel.plan', { day_id: owner, plan_id: id })
      if (target.state !== 'ready' || target.data?.plan == null) {
        setError(tr(target.error ?? FAILED))
        return false
      }
      try {
        await selectDriftPlan(store.transport, owner, target.data.plan)
        store.invalidate()
        openKernelPlan(id, owner)
        return true
      } catch (error) {
        setError(tr(messageOf(error)))
        return false
      }
    },
    [tree.data, store, requestVariant, openKernelPlan],
  )
  const pinWrites = useRef<Promise<boolean>>(Promise.resolve(true))
  useEffect(() => {
    pinWrites.current = Promise.resolve(true)
  }, [scenarioId])
  const writePin = useCallback(
    (orderId: string, pinned: boolean): Promise<boolean> => {
      const write = pinWrites.current.then(async () => {
        try {
          if (kernelDayId === null) {
            return false
          }
          await store.transport.command({ name: pinned ? 'manual-edit.pin' : 'manual-edit.unpin', day_id: kernelDayId, args: { order_id: orderId } })
          store.invalidate()
          return true
        } catch (e) {
          const reason = e instanceof KernelError ? e.reasons[0] : null
          setError(reason === null || reason === undefined ? stripStatus((e as Error).message) : tr(reason))
          return false
        }
      })
      pinWrites.current = write
      return write
    },
    [store, kernelDayId],
  )
  const togglePinned = useCallback(
    (orderId: string) => {
      const pinned = !required.has(orderId)
      toggleRequired(orderId)
      if (!kernelDayActive) {
        return
      }
      void writePin(orderId, pinned).then((written) => {
        if (!written) {
          toggleRequired(orderId)
        }
      })
    },
    [required, toggleRequired, kernelDayActive, writePin],
  )

  useEditorUrl({
    onRestored: () => setUrlRestored(true),
    days,
    daysReady: (catalog.scenarios.length > 0 || kernelDays.has(currentUrlState().day ?? scenarioId) || kernelPlanDay(tree.data, currentUrlState().plan) !== null) && tree.state !== 'loading',
    dayId: scenarioId,
    setDay: catalog.setScenarioId,
    planId: activePlanId,
    selection,
    at: cursorAt,
    openPlan,
    focusOrder: map.focusOrder,
    selectEngineer: map.selectEngineer,
    selectEngineers: map.selectEngineers,
    setAt,
  })

  const listSaved = useCallback(() => api.savedPlans(scenarioId), [scenarioId])

  const savePlan = async (name: string): Promise<string | void> => {
    if (kernelPlan === null) {
      if (kernelDayId !== null) {
        throw new Error(t('ui.tree.plan.action-failed'))
      }
      return saveCurrent(name)
    }
    try {
      const saved = await store.transport.command({ name: 'kernel.save', day_id: kernelPlan.day_id, plan_id: kernelPlan.id, expected_version: kernelPlan.version, args: { name } })
      store.invalidate()
      return saved.result.saved_id as string
    } catch (failure) {
      setError(tr(messageOf(failure)))
      throw failure
    }
  }

  const actions: EditorActions = {
    planDay: async (preset) => {
      if (kernelDayActive) {
        if (await pinWrites.current) {
          planning.run(preset?.params ?? params, preset)
        }
        return
      }
      await run(false, preset)
    },
    recomputePlan: planning.recompute,
    continueDay: async () => {
      if (kernelDayActive) {
        if (await pinWrites.current) {
          planning.run(params, undefined, true)
        }
        return
      }
      await run(true)
    },
    cancelRun: kernelDayActive ? planning.cancel : stopRun,
    openPlan,
    requestVariant,
    closePlan,
    selectForExecution,
    assign: assignRoute,
    unassign: (orderId) => assignRoute(orderId, null, 'best'),
    togglePinned,
    changeSettings,
    undo,
    save: (name) => savePlan(name ?? kernelPlan?.name ?? mine?.title ?? shownPlan?.id ?? scenarioId),
    saveCopy: async (name) => {
      if (kernelDayId === null) {
        copyPlan()
      }
      return savePlan(name)
    },
    listSaved,
    openSaved,
    removeSaved,
    exportReport: async () => {
      try {
        if (kernelPlan !== null) {
          const report = await exportPlanReport(kernelPlan.day_id, kernelPlan.id, currentLang())
          downloadText(`${kernelPlan.name ?? kernelPlan.id}.json`, report, 'application/json;charset=utf-8')
        } else if (plan !== null) {
          window.open(api.exportUrl(plan.id), '_blank', 'noreferrer')
        }
      } catch (failure) {
        setError(tr(messageOf(failure)))
      }
    },
    compare: (a, b, dayId) => {
      if (dayId !== undefined && dayId !== scenarioId) {
        catalog.setScenarioId(dayId)
      }
      setAnalysisPair({ a, b })
      setWorkspace('analysis')
    },
  }

  const editor: EditorContextValue = {
    workspace,
    setWorkspace,
    days,
    dayId: scenarioId,
    setDay: (id) => {
      setWorkspace('planning')
      catalog.setScenarioId(id)
    },
    upload: catalog.upload,
    uploading: catalog.uploading ? { progress: catalog.uploadProgress, cancel: catalog.cancelUpload } : null,
    plan: shownPlan,
    scenario: shownScenario,
    preview,
    busy: busy || planning.compute.state === 'running',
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
    applyEvent,
    review,
    openReviewDetails: () => eventReview.setDetails(true),
    openRecovery: recoveryAvailable ? () => {
      setReviewRecoveryOpen(review !== null)
      requestRecoveryTab()
      setWorkspace('planning')
    } : null,
    recoveryPlanId,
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
    compute: planning.compute,
    activePlanId,
    kernelPlanId,
    kernelDayId,
    kernelDay: kernelDayActive,
  }

  const slotProps = useMemo<SlotProps>(
    () => ({ dayId: kernelDayId, planId: recoveryPlanId ?? (kernelDayId === null ? null : activePlanId), planVersion: recoveryPlanId === null ? kernelPlan?.version ?? null : null, selection, at, workspace }),
    [kernelDayId, recoveryPlanId, activePlanId, kernelPlan?.version, selection, at, workspace],
  )

  return (
    <I18nProvider server={server}>
      <SlotContextProvider value={slotProps} kernel={kernel}>
        <EditorContext.Provider value={editor}>
          <EngineerColorContext.Provider value={colorOf}>
            <EngineerSelectionContext.Provider value={map.selectedEngineers}>
              <EngineerHoverContext.Provider value={map.hoverEngineer}>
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
              </EngineerHoverContext.Provider>
            </EngineerSelectionContext.Provider>
          </EngineerColorContext.Provider>
        </EditorContext.Provider>
      </SlotContextProvider>
    </I18nProvider>
  )
}

function editorDays(days: ScenarioBrief[], tree: ReturnType<typeof usePlanTree>['data'], currentId: string, engineers: number): ScenarioBrief[] {
  const known = new Set(days.map((day) => day.id))
  const added: ScenarioBrief[] = []
  for (const folder of tree?.folders ?? []) {
    for (const node of folder.days) {
      if (known.has(node.day.id)) {
        continue
      }
      known.add(node.day.id)
      added.push({
        id: node.day.id,
        name: node.day.title,
        date: node.day.date,
        orders: 0,
        engineers: node.day.id === currentId ? engineers || 12 : 12,
        engineers_min: 6,
        events: 0,
        office: node.day.folder ?? '',
      })
    }
  }
  return [...days, ...added]
}
