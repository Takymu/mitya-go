import { useCallback, useContext, useEffect, useRef, useState } from 'react'

import { api, streamJob } from './api'
import { DataContext } from './data/hooks'
import { importKernelFile } from './file/kernel-import'
import { tr } from './i18n/i18n'
import { cancelOperation, KernelError } from './kernel/client'
import { isAbort } from './plan-session'
import type { Scenario, ScenarioBrief, UploadProgress } from './types'
import { errorText } from './kernel/client'

const DEFAULT_SCENARIO = 'demo'

interface RunningUpload {
  controller: AbortController
  jobId: string | null
  operationId: string | null
}

export function useScenarioCatalog(onError: (message: string | null) => void, isKnown?: (id: string) => boolean) {
  const store = useContext(DataContext)
  const known = useRef(isKnown)
  known.current = isKnown
  const [scenarios, setScenarios] = useState<ScenarioBrief[]>([])
  const [scenarioId, setScenarioId] = useState(DEFAULT_SCENARIO)
  const [scenarioVersion, setScenarioVersion] = useState(0)
  const [uploading, setUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState<UploadProgress | null>(null)
  const uploadRef = useRef<RunningUpload | null>(null)

  const load = useCallback(() => {
    api
      .scenarios()
      .then((list) => {
        setScenarios(list)
        setScenarioId((current) => (list.length && !list.some((s) => s.id === current) && !known.current?.(current) ? list[0].id : current))
      })
      .catch((e) => onError((e as Error).message))
  }, [onError])
  useEffect(load, [load])

  const cancelUpload = useCallback(() => {
    const current = uploadRef.current
    uploadRef.current = null
    current?.controller.abort()
    setUploading(false)
    setUploadProgress(null)
    if (current?.jobId) {
      api.cancelJob(current.jobId).catch(() => undefined)
    }
    if (current?.operationId) {
      cancelOperation(current.operationId).catch(() => undefined)
    }
  }, [])

  const upload = useCallback(
    async (file: File) => {
      cancelUpload()
      const current: RunningUpload = { controller: new AbortController(), jobId: null, operationId: null }
      uploadRef.current = current
      setUploading(true)
      setUploadProgress(null)
      onError(null)
      try {
        const result = await importKernelFile(
          file,
          current.controller.signal,
          (id) => { current.operationId = id },
          (progress) => {
            if (uploadRef.current === current && progress !== null) {
              setUploadProgress({ stage: 'kernel', done: Math.round(progress * 100), total: 100 })
            }
          },
        )
        if (result.kind === 'cancelled' || current.controller.signal.aborted) {
          return
        }
        if (result.kind === 'done') {
          store.invalidate()
          await store.load('kernel.tree', {})
          if (uploadRef.current === current && !current.controller.signal.aborted) {
            setScenarioId(result.dayId)
          }
          return
        }
        const fallbackReason = errorText(result.reason)
        const { job_id } = await api.uploadJob(file, current.controller.signal)
        current.jobId = job_id
        if (current.controller.signal.aborted) {
          api.cancelJob(job_id).catch(() => undefined)
          return
        }
        const loaded = await streamJob<Scenario, UploadProgress>(job_id, {
          onProgress: (progress) => { if (uploadRef.current === current) setUploadProgress(progress) },
          signal: current.controller.signal,
        })
        const scenarios = await api.scenarios()
        if (uploadRef.current !== current || current.controller.signal.aborted) {
          return
        }
        setScenarios(scenarios)
        setScenarioId(loaded.id)
        setScenarioVersion((version) => version + 1)
        onError(tr('ui.file.upload.legacy-fallback', { reason: fallbackReason }))
      } catch (e) {
        if (!isAbort(e) && uploadRef.current === current && !current.controller.signal.aborted) {
          const reason = e instanceof KernelError ? tr(e.reasons[0] ?? 'ui.file.upload.kernel-error') : (e as Error).message
          onError(tr('ui.file.upload.failed', { reason }))
        }
      } finally {
        if (uploadRef.current === current) {
          uploadRef.current = null
          setUploading(false)
          setUploadProgress(null)
        }
      }
    },
    [onError, cancelUpload, store],
  )

  return { scenarios, scenarioId, setScenarioId, scenarioVersion, uploading, uploadProgress, upload, cancelUpload, reload: load }
}
