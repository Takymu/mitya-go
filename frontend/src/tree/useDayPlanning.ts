import { useEffect, useState } from 'react'

import { useKernelPlan } from '../data/hooks'
import { useT } from '../i18n/I18nProvider'
import { selectedPlanPresets } from '../settings/plan-presets'
import { useEditor } from '../shell/editor-context'
import { folderOf, folderPreset, useFolders } from './folders'
import type { TreeProject } from './project-tree'

interface PendingDay {
  id: string
  folder: string
  configure: boolean
}

export function useDayPlanning(project: TreeProject | undefined) {
  const { dayId, setDay, busy, kernelDay, kernelDayId, kernelPlanId, preview, scenario, actions, dialogs, params } = useEditor()
  const t = useT()
  const folders = useFolders()
  const [pending, setPending] = useState<PendingDay | null>(null)
  const loaded = useKernelPlan(pending !== null && kernelDay ? kernelDayId : null, kernelPlanId)

  const perform = (target: PendingDay) => {
    if (target.configure) {
      dialogs.openDialog('plan-settings', { folder: target.folder, oneOff: true })
    } else {
      void actions.planDay(selectedPlanPresets(t, folderPreset(target.folder), params))
    }
  }

  useEffect(() => {
    if (pending === null) {
      return
    }
    if (dayId !== pending.id) {
      setPending(null)
      return
    }
    const ready = kernelDay
      ? kernelDayId === pending.id && loaded.state === 'ready' && loaded.data?.day.id === pending.id
      : preview?.id === pending.id || scenario?.id === pending.id
    if (ready && !busy) {
      setPending(null)
      perform(pending)
    }
  }, [pending, dayId, busy, kernelDay, kernelDayId, loaded, preview?.id, scenario?.id, actions, dialogs])

  const request = (configure: boolean) => {
    if (project === undefined || busy) {
      return
    }
    const target = { id: project.id, folder: folderOf(folders, project), configure }
    if (project.id === dayId) {
      perform(target)
    } else {
      setPending(target)
      setDay(project.id)
    }
  }

  return { create: () => request(false), configure: () => request(true) }
}
