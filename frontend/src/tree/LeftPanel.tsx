import { useState } from 'react'
import { Filter, FolderPlus, Plus, SlidersHorizontal } from 'lucide-react'

import { cx } from '../classes'
import { runCommand } from '../commands/registry'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { createFolder, newFolderId, updateFolders } from './folders'
import { DATE_GROUPS, knownZoneFilter, PLAN_STATUSES, type TreeProject } from './project-tree'
import { ProjectTree } from './ProjectTree'
import { isFiltered, NO_FILTER, useTreeSettings, type TreeFilter } from './tree-settings'
import { useDayPlanning } from './useDayPlanning'
import { useCurrentFolderId, useProjects } from './useProjects'
import './tree.css'

export function LeftPanel() {
  const { plan, simTouched, busy, uploading, actions, dialogs } = useEditor()
  const t = useT()
  const folder = useCurrentFolderId()
  const { projects, currentId } = useProjects()
  const currentDay = projects.find((project) => project.id === currentId)
  const planning = useDayPlanning(currentDay)
  const [settings] = useTreeSettings()
  const [renaming, setRenaming] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const filtered = isFiltered(knownZoneFilter(settings.filter, projects))
  const [filtersOpen, setFiltersOpen] = useState(filtered)
  const settingsLabel = t('ui.tree.plan.settings')

  const addFolder = () => {
    const id = newFolderId()
    updateFolders((state) => createFolder(state, t('ui.tree.folder.new-name'), id))
    setRenaming(id)
  }

  return (
    <div className="tr-left">
      <div className="tr-start">
        <button type="button" className="primary tr-plan-create" title={currentDay ? t('ui.tree.plan.create-day', { name: currentDay.title }) : undefined} disabled={busy || !currentDay} onClick={planning.create}>
          <Plus className="glyph" strokeWidth="var(--line-2)" aria-hidden />
          {t('ui.tree.plan.create')}
        </button>
        <button type="button" className="tr-project-new" disabled={busy || uploading !== null} onClick={() => runCommand('file.new')}>
          <Plus className="glyph" strokeWidth="var(--line-2)" aria-hidden />
          {t('ui.tree.project.new')}
        </button>
        <button type="button" className="tr-plan-settings" disabled={busy} onClick={() => dialogs.openDialog('plan-settings', { folder })}>
          <SlidersHorizontal className="glyph" strokeWidth="var(--line-2)" aria-hidden />
          {settingsLabel}
        </button>
      </div>
      {plan && simTouched && (
        <button type="button" className="tr-continue" disabled={busy} onClick={() => void actions.continueDay()}>
          {t('ui.tree.plan.continue')}
        </button>
      )}
      <div className="tr-head">
        <input type="search" className="tr-search" name="project-search" autoComplete="off" aria-label={t('ui.tree.search')} placeholder={t('ui.tree.search.placeholder')} value={query} onChange={(event) => setQuery(event.target.value)} />
        <button
          type="button"
          className={cx('tr-act', filtered && 'is-on')}
          aria-label={t('ui.tree.filter')}
          title={t('ui.tree.filter')}
          aria-expanded={filtersOpen}
          onClick={() => setFiltersOpen(!filtersOpen)}
        >
          <Filter className="glyph" strokeWidth="var(--line-2)" aria-hidden />
        </button>
        <button type="button" className="tr-act" aria-label={t('ui.tree.folder.new')} title={t('ui.tree.folder.new')} onClick={addFolder}>
          <FolderPlus className="glyph" strokeWidth="var(--line-2)" aria-hidden />
        </button>
      </div>
      {filtersOpen && <Filters projects={projects} />}
      <ProjectTree renaming={renaming} onRenamed={() => setRenaming(null)} query={query} />
    </div>
  )
}

function Filters({ projects }: { projects: TreeProject[] }) {
  const t = useT()
  const [settings, update] = useTreeSettings()
  const filter = knownZoneFilter(settings.filter, projects)
  const zones = new Map(projects.filter((project) => project.zone !== null).map((project) => [project.zone, project.zoneTitle ?? project.zone]))
  const set = (patch: Partial<TreeFilter>) => update({ filter: { ...filter, ...patch } })
  const any = t('ui.tree.filter.any')

  return (
    <div className="tr-filters">
      <label>
        <span>{t('ui.tree.filter.zone')}</span>
        <select value={filter.zone ?? ''} onChange={(event) => set({ zone: event.target.value || null })}>
          <option value="">{any}</option>
          {[...zones].map(([zone, title]) => (
            <option key={zone} value={zone ?? ''}>
              {title}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span>{t('ui.tree.filter.period')}</span>
        <select value={filter.period ?? ''} onChange={(event) => set({ period: DATE_GROUPS.find((group) => group === event.target.value) ?? null })}>
          <option value="">{any}</option>
          {DATE_GROUPS.map((group) => (
            <option key={group} value={group}>
              {t(`ui.tree.group.${group}`)}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span>{t('ui.tree.filter.status')}</span>
        <select value={filter.status ?? ''} onChange={(event) => set({ status: PLAN_STATUSES.find((status) => status === event.target.value) ?? null })}>
          <option value="">{any}</option>
          {PLAN_STATUSES.map((status) => (
            <option key={status} value={status}>
              {t(`ui.tree.status.${status}`)}
            </option>
          ))}
        </select>
      </label>
      {isFiltered(filter) && (
        <button type="button" className="tr-reset" onClick={() => update({ filter: NO_FILTER })}>
          {t('ui.tree.filter.reset')}
        </button>
      )}
    </div>
  )
}
