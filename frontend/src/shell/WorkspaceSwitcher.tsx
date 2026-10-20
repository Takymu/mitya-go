import { useCommand } from '../commands/registry'
import { useDayMode, type DayMode } from '../day/day-mode'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { hhmm } from '../time'
import { useEditor, WORKSPACES, type EditorContextValue, type Workspace } from './editor-context'

const HOTKEYS: Record<Workspace, string> = { planning: 'Digit1', day: 'Digit2', analysis: 'Digit3' }

export function WorkspaceSwitcher() {
  const editor = useEditor()
  const t = useT()

  return (
    <nav className="sh-workspaces" aria-label={t('ui.shell.workspaces')}>
      {WORKSPACES.map((workspace) => (
        <WorkspaceTab key={workspace} workspace={workspace} editor={editor} t={t} />
      ))}
    </nav>
  )
}

function WorkspaceTab({ workspace, editor, t }: { workspace: Workspace; editor: EditorContextValue; t: Translator }) {
  const mode = useDayMode(editor.kernel)
  const title = t(`ui.shell.workspace.${workspace}`)
  const enabled = workspace === 'planning' || editor.plan !== null
  const active = editor.workspace === workspace
  const status = workspaceStatus(workspace, editor, t, editor.kernelDay ? mode : 'simulation')
  useCommand({ id: `workspace.${workspace}`, title, hotkey: HOTKEYS[workspace], enabled, run: () => editor.setWorkspace(workspace) })

  return (
    <button
      type="button"
      aria-current={active ? 'page' : undefined}
      className={active ? 'sh-ws on' : 'sh-ws'}
      disabled={!enabled}
      title={`${title} (${WORKSPACES.indexOf(workspace) + 1})`}
      onClick={() => editor.setWorkspace(workspace)}
    >
      <span className="sh-ws-name">{title}</span>
      <span className={status.alert ? 'sh-ws-status alert' : 'sh-ws-status'} role={status.alert ? 'status' : undefined} aria-hidden={status.text ? undefined : true}>
        {status.text}
      </span>
    </button>
  )
}

export function workspaceStatus(workspace: Workspace, editor: Pick<EditorContextValue, 'plan' | 'review' | 'sim' | 'simTouched'>, t: Translator, mode: DayMode = 'simulation'): { text: string; alert: boolean } {
  if (workspace === 'planning' && editor.plan !== null) {
    const { assigned, orders_total } = editor.plan.metrics
    return { text: t('ui.shell.status.assigned', { assigned, total: orders_total }), alert: false }
  }
  if (workspace === 'day' && editor.review !== null) {
    return { text: t('ui.shell.status.decision'), alert: true }
  }
  if (workspace === 'day' && mode === 'execution') {
    return { text: t('ui.day.mode.execution'), alert: false }
  }
  if (workspace === 'day' && editor.simTouched) {
    const time = hhmm(Math.floor(editor.sim.clock))
    return { text: editor.sim.playing ? time : t('ui.shell.status.paused', { time }), alert: false }
  }

  return { text: '', alert: false }
}
