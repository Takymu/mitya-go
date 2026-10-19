import { StatusTray } from '../analysis/StatusTray'
import { StopGlyph, useElapsed } from '../components/common'
import { useT } from '../i18n/I18nProvider'
import type { RunningJob } from '../types'
import { useEditor, type Upload } from './editor-context'

export function StatusBar() {
  const { job, uploading } = useEditor()

  return (
    <footer className="sh-status">
      <div className="sh-status-left">
        {job && <RunProgress job={job} />}
        {!job && uploading && <UploadProgressLine upload={uploading} />}
      </div>
      <StatusTray />
    </footer>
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
          <StopGlyph />
        </button>
      )}
    </div>
  )
}

function UploadProgressLine({ upload }: { upload: Upload }) {
  const t = useT()
  const stop = t('ui.shell.upload.stop')
  const text = upload.progress ? t('ui.shell.upload.geocode', { done: upload.progress.done, total: upload.progress.total }) : t('ui.shell.upload.loading')

  return (
    <div className="sh-run" role="status">
      <b>{text}</b>
      <button type="button" className="sh-run-stop" aria-label={stop} title={stop} onClick={upload.cancel}>
        <StopGlyph />
      </button>
    </div>
  )
}
