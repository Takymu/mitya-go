import { ChevronRight, Folder, FolderOpen, Plus } from 'lucide-react'
import { useEffect, useId, useRef, useState, type FocusEvent, type KeyboardEvent, type ReactNode } from 'react'

import { cx } from '../classes'
import { currentLang } from '../i18n/i18n'
import { useT } from '../i18n/I18nProvider'
import { ContextMenu } from '../shell/ContextMenu'
import { useEditor } from '../shell/editor-context'
import { folderOf, foldersFor, isZoneFolder, moveProject, renameFolder, updateFolders, useFolders, type FolderState, type TreeFolder } from './folders'
import { DayItem } from './DayItem'
import { DayContextMenu } from './DayContextMenu'
import { DayMetaDialog, type DayField } from './DayMetaDialog'
import { PendingPlan } from './PendingPlan'
import { useDayPlanning } from './useDayPlanning'
import { PlanActions } from './PlanActions'
import { PlanAcceptanceDialog } from './PlanAcceptanceDialog'
import { PlanRecomputeDialog } from './PlanRecomputeDialog'
import { useContextTarget } from './useContextTarget'
import { PlanRow } from './PlanRow'
import { filterProjects, groupProjects, knownZoneFilter, type ProjectGroup, type TreePlan, type TreeProject } from './project-tree'
import { isFiltered, useTreeSettings, type TreeSettings } from './tree-settings'
import { isComparable, useProjects, type Projects } from './useProjects'

interface FolderView {
  folder: TreeFolder
  projects: TreeProject[]
}

const TREE_ITEMS = '.tr-day-create, .tr-toggle, .tr-project-open, .tr-plan-open, .tr-pending-open, .tr-more'

interface TreeData {
  data: Projects
  settings: TreeSettings
  folderState: FolderState
  folders: TreeFolder[]
  query: string
}

export function ProjectTree({ renaming, onRenamed, query = '' }: { renaming: string | null; onRenamed: () => void; query?: string }) {
  const t = useT()
  const data = useProjects()
  const folderState = useFolders()
  const [settings] = useTreeSettings()
  const upload = useFolderUpload(data.projects)
  const search = query.trim().toLocaleLowerCase()

  const filter = knownZoneFilter(settings.filter, data.projects)
  const visible = filterProjects(data.projects, filter, data.today)
  const folders = foldersFor(folderState, data.projects)
  const tree: TreeData = { data, settings, folderState, folders, query: search }
  const views: FolderView[] = folders
    .map((folder) => ({ folder, projects: searchProjects(visible.filter((project) => folderOf(folderState, project) === folder.id), folderName(folder, t('ui.tree.folder.no-zone')), search) }))
    .filter((view) => view.projects.length > 0 || (search === '' && !isFiltered(filter) && !isZoneFolder(view.folder.id)))

  const refreshOnEntry = (event: FocusEvent<HTMLElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget)) {
      data.refreshSaved()
    }
  }

  return (
    <nav className="tr-tree" aria-label={t('ui.tree.tree')} onPointerEnter={data.refreshSaved} onFocus={refreshOnEntry} onKeyDown={treeKeys}>
      {upload.input}
      {views.length === 0 && (search !== '' || isFiltered(filter)) && <p className="tr-empty" role="status">{t(search === '' ? 'ui.tree.filter.empty' : 'ui.tree.dialog.empty')}</p>}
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

function searchProjects(projects: TreeProject[], folder: string, query: string): TreeProject[] {
  if (query === '' || folder.toLocaleLowerCase().includes(query)) {
    return projects
  }
  return projects.flatMap((project) => {
    if (`${project.title} ${project.date} ${shortDate(project.date)}`.toLocaleLowerCase().includes(query)) {
      return [project]
    }
    const plans = project.plans.filter((plan) => plan.name.toLocaleLowerCase().includes(query))
    return plans.length > 0 ? [{ ...project, plans }] : []
  })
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
  const expanded = !empty && (open || tree.query !== '')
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
            aria-expanded={empty ? undefined : expanded}
            onClick={() => setOpen(!open)}
            onDoubleClick={() => setEditing(true)}
            onKeyDown={(event) => event.key === 'F2' && setEditing(true)}
          >
            {expanded
              ? <FolderOpen className="glyph tr-folder-icon" strokeWidth="var(--line-2)" aria-hidden data-state="open" />
              : <Folder className="glyph tr-folder-icon" strokeWidth="var(--line-2)" aria-hidden data-state="closed" />}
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
      {(open || tree.query !== '') && groups.map((group) => <DateGroupList key={group.key} group={group} tree={tree} folderLabel={name} />)}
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
    <div className={cx('tr-group', group.key !== 'all' && 'is-grouped')}>
      {group.key !== 'all' && (
        <button type="button" className="tr-toggle tr-group-name" aria-expanded={open || tree.query !== ''} onClick={() => setOpen(!open)}>
          <Chevron open={open || tree.query !== ''} />
          {t(`ui.tree.group.${group.key}`)}
          {!open && <span className="tr-count">{group.projects.length}</span>}
        </button>
      )}
      {(open || tree.query !== '') && (
        <ul className="tr-projects">
          {group.projects.map((project) => (
            <ProjectItem key={project.id} project={project} tree={tree} folderLabel={folderLabel} />
          ))}
        </ul>
      )}
    </div>
  )
}

function ProjectItem({ project, tree, folderLabel }: { project: TreeProject; tree: TreeData; folderLabel: string }) {
  const t = useT()
  const label = projectLabel(project, folderLabel)
  const { setDay, busy } = useEditor()
  const { data } = tree
  const context = useContextTarget()
  const [edit, setEdit] = useState<{ field: DayField; returnFocus: HTMLElement } | null>(null)
  const planning = useDayPlanning(project)
  const createLabel = t('ui.tree.plan.create-day', { name: project.title })
  const current = project.id === data.currentId

  return (
    <DayItem
      reveal={tree.query !== ''}
      project={project}
      current={current}
      disabled={busy && !current}
      title={label.title}
      date={label.date}
      onOpen={() => setDay(project.id)}
      onContextMenu={context.onContextMenu}
      onKeyDown={context.onKeyDown}
      actions={<>
        {context.target && <DayContextMenu project={project} {...context.target} onClose={context.close} onCreate={planning.create} onSettings={planning.configure} onEdit={(field) => setEdit({ field, returnFocus: context.target!.returnFocus })} />}
        {edit && <DayMetaDialog project={project} initialFocus={edit.field} returnFocus={edit.returnFocus} onClose={() => setEdit(null)} />}
      </>}
      headerAction={
        <button type="button" className="tr-act tr-day-create" aria-label={createLabel} title={createLabel} disabled={busy} onClick={planning.create}>
          <Plus className="glyph" strokeWidth="var(--line-2)" aria-hidden />
        </button>
      }
      pending={<PendingPlan plans={project.plans.filter((plan) => plan.running)} />}
    >
      <PlanList plans={project.plans.filter((plan) => !plan.running)} data={data} dayId={project.id} label={t('ui.tree.project.plans', { name: project.title })} />
    </DayItem>
  )
}

export function PlanList({ plans, data, dayId, label }: { plans: TreePlan[]; data: Projects; dayId: string; label: string }) {
  const t = useT()
  const { actions, sim, busy, review } = useEditor()
  const [recomputing, setRecomputing] = useState<TreePlan | null>(null)
  const [obsoleteOpen, setObsoleteOpen] = useState(false)
  const obsoleteId = useId()
  const [accepting, setAccepting] = useState<TreePlan | null>(null)
  const returnFocus = useRef<HTMLElement | null>(null)
  const dayPlans = data.projects.find((project) => project.id === dayId)?.plans ?? plans
  const accepted = dayPlans.find((plan) => plan.status === 'selected' || plan.status === 'executing') ?? null
  const obsolete = plans.filter((plan) => plan.stale && (!plan.edited || plan.recomputed) && plan.id !== accepted?.id)
  const alternatives = plans.filter((plan) => !plan.running && plan.id !== accepted?.id && !obsolete.includes(plan))
  const openId = data.currentPlanId
  const openTotal = plans.find((plan) => plan.id === openId)?.summary?.total ?? null

  const compareWith = (plan: TreePlan) => {
    if (accepted === null || plan.id === accepted.id || !isComparable(plan)) {
      return null
    }
    return () => actions.compare(accepted.id, plan.id, dayId)
  }

  const selectable = (plan: TreePlan) => {
    if (plan.stale || !data.kernelDays.has(dayId) || !isComparable(plan) || plan.status === 'selected' || plan.status === 'executing') {
      return null
    }
    return () => {
      returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      setAccepting(plan)
    }
  }

  const row = (plan: TreePlan) => {
    const content = (
      <PlanRow
        plan={plan}
        current={plan.id === openId}
        locked={sim.playing || review !== null}
        busy={busy && !plan.preview}
        openTotal={openTotal}
        onOpen={() => data.open(plan)}
        onHover={data.hover}
        onCompare={compareWith(plan)}
        onSelect={selectable(plan)}
        onRecompute={data.kernelDays.has(dayId) && plan.stale ? () => {
          returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
          setRecomputing(plan)
        } : undefined}
      />
    )
    return plan.preview ? <li key={plan.id} className="tr-plan-context">{content}</li> : (
      <PlanActions key={plan.id} plan={plan} data={data} dayId={dayId} accepted={accepted} baseline={plans.find((item) => item.baseline) ?? null}>
        {content}
      </PlanActions>
    )
  }

  return (
    <div className="tr-plans" aria-label={label}>
      {recomputing && <PlanRecomputeDialog plan={recomputing} dayId={dayId} returnFocus={returnFocus.current} onRecompute={actions.recomputePlan} onClose={() => setRecomputing(null)} />}
      {accepting && <PlanAcceptanceDialog plan={accepting} accepted={accepted} dayId={dayId} returnFocus={returnFocus.current} onAccept={actions.selectForExecution} onClose={() => setAccepting(null)} />}
      <section className="tr-plan-group" aria-label={t('ui.tree.plan.accepted')}>
        <h3>{t('ui.tree.plan.accepted')}</h3>
        {accepted ? <ul>{row(accepted)}</ul> : <p className="tr-plan-empty">{t('ui.tree.plan.not-accepted')}</p>}
      </section>
      {alternatives.length > 0 && (
        <section className="tr-plan-group" aria-label={t('ui.tree.plan.considered')}>
          <h3>{t('ui.tree.plan.considered')}</h3>
          <ul>{alternatives.map(row)}</ul>
        </section>
      )}
      {obsolete.length > 0 && (
        <section className="tr-plan-group tr-obsolete" aria-label={t('ui.tree.plan.obsolete')}>
          <h3>
            <button type="button" className="tr-toggle tr-obsolete-toggle" aria-expanded={obsoleteOpen} aria-controls={obsoleteId} onClick={() => setObsoleteOpen(!obsoleteOpen)}>
              <Chevron open={obsoleteOpen} />
              {t('ui.tree.plan.obsolete')}
              <span className="tr-count">{obsolete.length}</span>
            </button>
          </h3>
          {obsoleteOpen && <ul id={obsoleteId}>{obsolete.map(row)}</ul>}
        </section>
      )}
    </div>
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
    <ChevronRight className={cx('glyph tr-chevron', open && 'open')} strokeWidth="var(--line-2)" aria-hidden />
  )
}
