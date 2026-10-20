import { useState } from 'react'

import { cx } from '../classes'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { createFolder, newFolderId, updateFolders } from './folders'
import { DATE_GROUPS, knownZoneFilter, PLAN_STATUSES, type TreeProject } from './project-tree'
import { ProjectTree } from './ProjectTree'
import { isFiltered, NO_FILTER, useTreeSettings, type TreeFilter } from './tree-settings'
import { usePlanDay } from './useTreeCommands'
import { useProjects } from './useProjects'
import './tree.css'

export function LeftPanel() {
  const { plan, simTouched, busy, days, actions, dialogs } = useEditor()
  const t = useT()
  const planDay = usePlanDay()
  const { projects } = useProjects()
  const [settings] = useTreeSettings()
  const [renaming, setRenaming] = useState<string | null>(null)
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
        <button type="button" className="primary tr-plan-new" title={t('ui.tree.plan.new.hint')} disabled={busy || days.length === 0} onClick={planDay}>
          <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
            <path d="M8 3v10M3 8h10" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
          </svg>
          {t('ui.tree.plan.new')}
        </button>
        <button type="button" className="tr-plan-settings" aria-label={settingsLabel} title={settingsLabel} disabled={busy} onClick={() => dialogs.openDialog('plan-settings')}>
          <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
            <path d="M2.5 4.5h6m3 0h2M2.5 11.5h2m3 0h6M10 3v3M6 10v3" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          </svg>
        </button>
      </div>
      {plan && simTouched && (
        <button type="button" className="tr-continue" disabled={busy} onClick={() => void actions.continueDay()}>
          {t('ui.tree.plan.continue')}
        </button>
      )}
      <div className="tr-head">
        <h2>{t('ui.tree.projects')}</h2>
        <button
          type="button"
          className={cx('tr-act', filtered && 'is-on')}
          aria-label={t('ui.tree.filter')}
          title={t('ui.tree.filter')}
          aria-expanded={filtersOpen}
          onClick={() => setFiltersOpen(!filtersOpen)}
        >
          <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
            <path d="M2.5 3.5h11L9.3 8.6v4l-2.6 1.2V8.6z" fill={filtered ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
          </svg>
        </button>
        <button type="button" className="tr-act" aria-label={t('ui.tree.folder.new')} title={t('ui.tree.folder.new')} onClick={addFolder}>
          <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
            <path d="M2 4h4l1.5 1.5H14v7.5H2zM8 7.5v4M6 9.5h4" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" strokeLinecap="round" />
          </svg>
        </button>
      </div>
      {filtersOpen && <Filters projects={projects} />}
      <ProjectTree renaming={renaming} onRenamed={() => setRenaming(null)} />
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
