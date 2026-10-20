import { useEffect, useRef, useState, type FocusEvent, type KeyboardEvent, type ReactNode } from 'react'

import { cx } from '../classes'
import { currentLang } from '../i18n/i18n'
import { useT } from '../i18n/I18nProvider'
import { ContextMenu } from '../shell/ContextMenu'
import { useEditor } from '../shell/editor-context'
import { folderOf, foldersFor, isZoneFolder, moveProject, orderedProjects, renameFolder, reorderProject, updateFolders, useFolders, type FolderState, type TreeFolder } from './folders'
import { DayItem } from './DayItem'
import { PlanActions } from './PlanActions'
import { useContextTarget } from './useContextTarget'
import { PlanRow } from './PlanRow'
import { filterProjects, groupProjects, knownZoneFilter, splitPlans, type ProjectGroup, type TreePlan, type TreeProject } from './project-tree'
import { isFiltered, useTreeSettings, type TreeSettings } from './tree-settings'
import { isComparable, useBaselinePlan, useProjects, type Projects } from './useProjects'

interface FolderView {
  folder: TreeFolder
  projects: TreeProject[]
}

const TREE_ITEMS = '.tr-day-toggle, .tr-toggle, .tr-project-open, .tr-plan-open, .tr-more'

interface TreeData {
  data: Projects
  settings: TreeSettings
  folderState: FolderState
  folders: TreeFolder[]
}

export function ProjectTree({ renaming, onRenamed }: { renaming: string | null; onRenamed: () => void }) {
  const t = useT()
  const data = useProjects()
  const folderState = useFolders()
  const [settings] = useTreeSettings()
  const upload = useFolderUpload(data.projects)

  const filter = knownZoneFilter(settings.filter, data.projects)
  const visible = filterProjects(data.projects, filter, data.today)
  const folders = foldersFor(folderState, data.projects)
  const tree: TreeData = { data, settings, folderState, folders }
  const views: FolderView[] = folders
    .map((folder) => ({ folder, projects: visible.filter((project) => folderOf(folderState, project) === folder.id) }))
    .filter((view) => view.projects.length > 0 || (!isFiltered(filter) && !isZoneFolder(view.folder.id)))

  const refreshOnEntry = (event: FocusEvent<HTMLElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget)) {
      data.refreshSaved()
    }
  }

  return (
    <nav className="tr-tree" aria-label={t('ui.tree.tree')} onPointerEnter={data.refreshSaved} onFocus={refreshOnEntry} onKeyDown={treeKeys}>
      {upload.input}
      {views.length === 0 && isFiltered(filter) && <p className="tr-empty">{t('ui.tree.filter.empty')}</p>}
      {views.map((view) => (
        <FolderSection
          key={view.folder.id}
          view={view}
          tree={tree}
          renaming={renaming === view.folder.id}
          onRename={onRenamed}
          onUpload={() => upload.pick(view.folder.id)}
        />
      ))}
    </nav>
  )
}

export function shortDate(isoDay: string): string {
  const time = Date.parse(isoDay)
  if (Number.isNaN(time)) {
    return isoDay
  }

  return new Intl.DateTimeFormat(currentLang(), { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' }).format(time)
}

export function projectLabel(project: TreeProject, folderLabel: string): { title: string; date: string | null } {
  const date = shortDate(project.date)

  return project.title === folderLabel ? { title: date, date: null } : { title: project.title, date }
}

export function moveFocus(container: HTMLElement, selector: string, step: number): boolean {
  const items = [...container.querySelectorAll<HTMLElement>(selector)].filter((item) => !item.matches(':disabled'))
  const active = document.activeElement
  const exact = items.findIndex((item) => item === active)
  const index = exact === -1 ? items.findIndex((item) => item.closest('.tr-row, li')?.contains(active)) : exact
  const next = items[index === -1 ? (step > 0 ? 0 : items.length - 1) : index + step]
  next?.focus()

  return next !== undefined
}

function treeKeys(event: KeyboardEvent<HTMLElement>) {
  const target = event.target
  if (target instanceof HTMLInputElement || !(target instanceof HTMLElement)) {
    return
  }
  const expanded = target.getAttribute('aria-expanded')
  if ((event.key === 'ArrowRight' && expanded === 'false') || (event.key === 'ArrowLeft' && expanded === 'true')) {
    event.preventDefault()
    target.click()
    return
  }
  if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && moveFocus(event.currentTarget, TREE_ITEMS, event.key === 'ArrowDown' ? 1 : -1)) {
    event.preventDefault()
  }
}

export function folderName(folder: TreeFolder, noZone: string): string {
  return folder.name ?? noZone
}

interface FolderSectionProps {
  view: FolderView
  tree: TreeData
  renaming: boolean
  onRename: () => void
  onUpload: () => void
}

function FolderSection({ view, tree, renaming, onRename, onUpload }: FolderSectionProps) {
  const t = useT()
  const { busy } = useEditor()
  const context = useContextTarget()
  const [open, setOpen] = useState(true)
  const [editing, setEditing] = useState(renaming)
  const toggle = useRef<HTMLButtonElement>(null)
  const refocus = useRef(false)
  const { folder, projects } = view
  const name = folderName(folder, t('ui.tree.folder.no-zone'))
  const groups = groupProjects(projects, tree.data.today, tree.settings.grouped)
  const empty = projects.length === 0
  const renamingNow = editing || renaming

  useEffect(() => {
    if (!renamingNow && refocus.current) {
      refocus.current = false
      toggle.current?.focus()
    }
  }, [renamingNow])

  const finish = (next: string | null, byKey: boolean) => {
    refocus.current = byKey
    setEditing(false)
    onRename()
    const trimmed = next?.trim() ?? ''
    if (trimmed !== '' && trimmed !== name) {
      updateFolders((state) => renameFolder(state, folder.id, trimmed))
    }
  }

  return (
    <section className="tr-folder">
      {context.target && <ContextMenu label={name} {...context.target} onClose={context.close}>
        <button type="button" role="menuitem" onClick={() => setOpen(!open)}>{t(open ? 'ui.tree.folder.collapse' : 'ui.tree.folder.expand')}</button>
        <button type="button" role="menuitem" onClick={() => setEditing(true)}>{t('ui.tree.folder.rename')}</button>
        <button type="button" role="menuitem" disabled={busy} onClick={onUpload}>{t('ui.tree.folder.add')}</button>
      </ContextMenu>}
      <div className="tr-row tr-folder-head" onContextMenu={context.onContextMenu} onKeyDown={context.onKeyDown}>
        {renamingNow ? (
          <RenameField value={name} label={t('ui.tree.folder.name')} onDone={finish} />
        ) : (
          <button
            ref={toggle}
            type="button"
            className="tr-toggle tr-folder-name"
            title={name}
            aria-expanded={empty ? undefined : open}
            onClick={() => setOpen(!open)}
            onDoubleClick={() => setEditing(true)}
            onKeyDown={(event) => event.key === 'F2' && setEditing(true)}
          >
            {empty ? <span className="tr-chevron" aria-hidden /> : <Chevron open={open} />}
            <span className="tr-text">{name}</span>
          </button>
        )}
        <span className="tr-row-actions">
          <IconButton label={t('ui.tree.folder.rename')} onClick={() => setEditing(true)}>
            <path d="M3 13h2.5L13 5.5 10.5 3 3 10.5z" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
          </IconButton>
          <IconButton label={t('ui.tree.folder.add')} disabled={busy} onClick={onUpload}>
            <path d="M8 10.5V2.5M5 5.5l3-3 3 3M2.5 9.5v4h11v-4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
          </IconButton>
        </span>
      </div>
      {open && groups.map((group) => <DateGroupList key={group.key} group={group} tree={tree} folderLabel={name} />)}
    </section>
  )
}

function DateGroupList({ group, tree, folderLabel }: { group: ProjectGroup; tree: TreeData; folderLabel: string }) {
  const t = useT()
  const holdsCurrent = group.projects.some((project) => project.id === tree.data.currentId)
  const [open, setOpen] = useState(group.key === 'all' || !tree.settings.collapsed.includes(group.key) || holdsCurrent)

  useEffect(() => {
    if (holdsCurrent) {
      setOpen(true)
    }
  }, [holdsCurrent])

  return (
    <div className="tr-group">
      {group.key !== 'all' && (
        <button type="button" className="tr-toggle tr-group-name" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Chevron open={open} />
          {t(`ui.tree.group.${group.key}`)}
          {!open && <span className="tr-count">{group.projects.length}</span>}
        </button>
      )}
      {open && (
        <ul className="tr-projects">
          {orderedProjects(tree.folderState, group.projects).map((project) => (
            <ProjectItem key={project.id} project={project} projects={group.projects} tree={tree} folderLabel={folderLabel} />
          ))}
        </ul>
      )}
    </div>
  )
}

function ProjectItem({ project, projects, tree, folderLabel }: { project: TreeProject; projects: TreeProject[]; tree: TreeData; folderLabel: string }) {
  const t = useT()
  const label = projectLabel(project, folderLabel)
  const { setDay, busy, dialogs, actions } = useEditor()
  const { data, settings } = tree
  const context = useContextTarget()
  const current = project.id === data.currentId
  const here = folderOf(tree.folderState, project)
  const ordered = orderedProjects(tree.folderState, projects)
  const position = ordered.findIndex((item) => item.id === project.id)
  const previous = ordered[position - 1]
  const next = ordered[position + 1]
  const destinations = tree.folders.filter((folder) => folder.id !== here && (folder.zone === project.zone || (!isZoneFolder(folder.id) && !Object.values(tree.folderState.placement).includes(folder.id))))

  return (
    <DayItem project={project} projects={projects} current={current} disabled={busy && !current} title={label.title} date={label.date} onOpen={() => setDay(project.id)} onContextMenu={context.onContextMenu} onKeyDown={context.onKeyDown} actions={context.target && <ContextMenu label={project.title} {...context.target} onClose={context.close}>
        <button type="button" role="menuitem" disabled={busy} onClick={() => setDay(project.id)}>{t('ui.tree.project.open')}</button>
        <button type="button" role="menuitem" disabled={busy || !current} onClick={() => void actions.planDay()}>{t('ui.tree.plan.new')}</button>
        <button type="button" role="menuitem" disabled={busy || !current} onClick={() => dialogs.openDialog('plan-settings')}>{t('ui.tree.plan.settings')}</button>
        <button type="button" role="menuitem" disabled={busy || !previous} onClick={() => updateFolders((state) => reorderProject(state, project, previous, projects))}>{t('ui.tree.project.move-up')}</button>
        <button type="button" role="menuitem" disabled={busy || !next} onClick={() => updateFolders((state) => reorderProject(state, project, next, projects))}>{t('ui.tree.project.move-down')}</button>
        {destinations.map((folder) => <button key={folder.id} type="button" role="menuitem" disabled={busy} onClick={() => updateFolders((state) => moveProject(state, project, folder.id))}>{t('ui.tree.project.move-to', { name: folderName(folder, t('ui.tree.folder.no-zone')) })}</button>)}
      </ContextMenu>}>
      <PlanList plans={project.plans} data={data} limit={settings.visiblePlans} label={t('ui.tree.project.plans', { name: project.title })} />
    </DayItem>
  )
}

function PlanList({ plans, data, limit, label }: { plans: TreePlan[]; data: Projects; limit: number; label: string }) {
  const t = useT()
  const { actions, sim } = useEditor()
  const [all, setAll] = useState(false)
  const baseline = useBaselinePlan(data.currentPlanId, !data.fromKernel)
  const listed = baseline === null ? plans : [baseline, ...plans]
  const { shown, hidden } = splitPlans(listed, limit)
  const rows = all ? listed : shown
  const openId = data.currentPlanId
  const openTotal = plans.find((plan) => plan.id === openId)?.summary?.total ?? null

  const compareWith = (plan: TreePlan) => {
    if (openId === null || plan.id === openId || !isComparable(plan)) {
      return null
    }
    return () => actions.compare(openId, plan.id)
  }

  const selectable = (plan: TreePlan) => {
    if (!data.fromKernel || !isComparable(plan) || plan.status === 'selected' || plan.status === 'executing') {
      return null
    }
    return () => actions.selectForExecution(plan.id)
  }

  return (
    <ul className="tr-plans" aria-label={label}>
      {rows.map((plan) => (
        <PlanActions key={plan.id} plan={plan} data={data} baseline={listed.find((item) => item.baseline) ?? null}>
        <PlanRow
          plan={plan}
          current={plan.id === openId}
          locked={sim.playing}
          openTotal={openTotal}
          onOpen={() => data.open(plan)}
          onHover={data.hover}
          onCompare={compareWith(plan)}
          onSelect={selectable(plan)}
        />
        </PlanActions>
      ))}
      {hidden.length > 0 && (
        <li>
          <button type="button" className="tr-more" aria-expanded={all} onClick={() => setAll(!all)}>
            {all ? t('ui.tree.less') : t('ui.tree.more', { count: hidden.length })}
          </button>
        </li>
      )}
    </ul>
  )
}


function RenameField({ value, label, onDone }: { value: string; label: string; onDone: (next: string | null, byKey: boolean) => void }) {
  const [text, setText] = useState(value)
  const done = useRef(false)

  const finish = (next: string | null, byKey: boolean) => {
    if (done.current) {
      return
    }
    done.current = true
    onDone(next, byKey)
  }

  const onKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter') {
      finish(text, true)
    }
    if (event.key === 'Escape') {
      event.stopPropagation()
      finish(null, true)
    }
  }

  return (
    <input
      className="tr-rename"
      aria-label={label}
      value={text}
      autoFocus
      onFocus={(event) => event.currentTarget.select()}
      onChange={(event) => setText(event.target.value)}
      onKeyDown={onKey}
      onBlur={() => finish(text, false)}
    />
  )
}

function useFolderUpload(projects: TreeProject[]) {
  const { upload, uploading } = useEditor()
  const input = useRef<HTMLInputElement>(null)
  const picking = useRef<string | null>(null)
  const pending = useRef<{ folder: string; known: Set<string> } | null>(null)
  const active = uploading !== null

  useEffect(() => {
    const target = pending.current
    if (target === null) {
      return
    }
    const fresh = projects.filter((project) => !target.known.has(project.id))
    if (fresh.length > 0) {
      updateFolders((state) => fresh.reduce((next, project) => moveProject(next, project, target.folder), state))
    }
    if (fresh.length > 0 || !active) {
      pending.current = null
    }
  }, [projects, active])

  const element = (
    <input
      ref={input}
      type="file"
      accept=".csv,.json"
      hidden
      onChange={(event) => {
        const picked = event.target.files?.[0]
        const folder = picking.current
        event.target.value = ''
        picking.current = null
        if (picked && folder !== null) {
          pending.current = { folder, known: new Set(projects.map((project) => project.id)) }
          upload(picked, folder)
        }
      }}
    />
  )

  const pick = (folder: string) => {
    picking.current = folder
    input.current?.click()
  }

  return { input: element, pick }
}

interface IconButtonProps {
  label: string
  expanded?: boolean
  disabled?: boolean
  onClick: () => void
  children: ReactNode
}

function IconButton({ label, expanded, disabled, onClick, children }: IconButtonProps) {
  return (
    <button type="button" className="tr-act" aria-label={label} title={label} aria-expanded={expanded} aria-haspopup={expanded === undefined ? undefined : 'menu'} disabled={disabled} onClick={onClick}>
      <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
        {children}
      </svg>
    </button>
  )
}

function Chevron({ open }: { open: boolean }) {
  return (
    <svg className={cx('glyph tr-chevron', open && 'open')} viewBox="0 0 16 16" aria-hidden>
      <path d="M6 4.5L9.5 8 6 11.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}
