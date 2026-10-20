import { X } from 'lucide-react'

import { StatusTray } from '../analysis/StatusTray'
import { useElapsed } from '../components/common'
import { useLastCompute } from '../data/last-compute'
import { computeProgressMessage, computeRemaining, type ComputeStatus } from '../data/useCompute'
import type { Message } from '../kernel/types'
import { useT } from '../i18n/I18nProvider'
import type { RunningJob } from '../types'
import { useEditor, type Upload } from './editor-context'

export function StatusBar() {
  const { job, uploading, compute } = useEditor()
  const last = useLastCompute()
  const running = job === null && last?.state === 'running' ? last : null
  const finished = job === null && uploading === null && running === null ? finishedCompute(last) : null

  return (
    <footer className="sh-status">
      <div className="sh-status-left">
        {job && <RunProgress job={job} />}
        {!job && uploading && <UploadProgressLine upload={uploading} />}
        {running && <ComputeProgress compute={running} onCancel={() => { void compute.cancel() }} />}
        {finished && <FinishedRun compute={finished} />}
      </div>
      <StatusTray />
    </footer>
  )
}

const READY: Message = { key: 'ui.shell.run.ready', params: {} }
const OPERATION_DONE = 'kernel.operation.done'

export function finishedCompute(compute: ComputeStatus | null): ComputeStatus | null {
  if (compute === null || compute.state === 'idle' || compute.state === 'running') {
    return null
  }
  if (compute.state === 'done') {
    return { ...compute, message: compute.message === null || compute.message.key === OPERATION_DONE ? READY : compute.message }
  }

  return compute.message === null ? null : compute
}

function FinishedRun({ compute }: { compute: ComputeStatus }) {
  const t = useT()

  return (
    <div className="sh-run" role="status">
      <b>{t(compute.message!)}</b>
    </div>
  )
}

function ComputeProgress({ compute, onCancel }: { compute: ComputeStatus; onCancel: () => void }) {
  const t = useT()
  const percent = compute.progress === null ? 0 : Math.min(99, Math.round(compute.progress * 100))
  const remaining = computeRemaining(compute)
  const label = t(computeProgressMessage(compute))
  const stop = t('ui.shell.run.stop')

  return (
    <div className="sh-run">
      <span className="sh-run-bar" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
        <i style={{ width: `${percent}%` }} />
      </span>
      <b>{label}</b>
      <span>{t('ui.shell.run.percent', { percent })}</span>
      {remaining !== null && <span>{t('ui.shell.run.remaining', { seconds: remaining })}</span>}
      <button type="button" className="sh-run-stop" aria-label={stop} title={stop} onClick={onCancel}>
        <X className="glyph" strokeWidth="var(--line-2)" aria-hidden />
      </button>
    </div>
  )
}

function RunProgress({ job }: { job: RunningJob }) {
  const { live, actions } = useEditor()
  const t = useT()
  const elapsed = useElapsed(job.startedAt)
  const progress = live.liveProgress ?? job.last
  const share = Math.min(elapsed / Math.max(job.budgetS, 1), 1)
  const stop = t('ui.shell.run.stop')

  return (
    <div className="sh-run">
      <span className="sh-run-bar" aria-hidden>
        <i style={{ width: `${Math.round(share * 100)}%` }} />
      </span>
      <b role="status">{job.label}</b>
      <span>{t('ui.shell.run.elapsed', { elapsed: Math.floor(elapsed), budget: job.budgetS })}</span>
      {progress && <span>{t('ui.shell.run.assigned', { assigned: progress.assigned, total: progress.total })}</span>}
      {job.kind === 'plan' && (
        <button type="button" className="sh-run-stop" aria-label={stop} title={stop} onClick={actions.cancelRun}>
          <X className="glyph" strokeWidth="var(--line-2)" aria-hidden />
        </button>
      )}
    </div>
  )
}

function UploadProgressLine({ upload }: { upload: Upload }) {
  const t = useT()
  const stop = t('ui.shell.upload.stop')
  const text = upload.progress?.stage === 'kernel'
    ? t('ui.shell.upload.kernel', { percent: upload.progress.done })
    : upload.progress
      ? t('ui.shell.upload.geocode', { done: upload.progress.done, total: upload.progress.total })
      : t('ui.shell.upload.loading')

  return (
    <div className="sh-run" role="status">
      <b>{text}</b>
      <button type="button" className="sh-run-stop" aria-label={stop} title={stop} onClick={upload.cancel}>
        <X className="glyph" strokeWidth="var(--line-2)" aria-hidden />
      </button>
    </div>
  )
}
