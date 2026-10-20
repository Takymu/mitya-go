import { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react'

import { cx } from '../classes'
import { DayPanel } from '../day/DayPanel'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { useUrlState } from '../state/useUrlState'
import { Maximizable } from '../shell/Maximizable'
import { activePlugins } from '../slots/registry'
import { PluginBoundary, useSlotContext } from '../slots/Slot'
import { ScheduleDock } from '../workspaces/ScheduleDock'
import { EngineerList, listedEngineers } from './EngineerList'
import { OrdersTable, visibleOrders } from './OrdersTable'
import { TagBar } from './TagBar'
import { availableTags, engineerRowTags, orderRowTags } from './tags-filter'
import { NO_DAY_TAGS } from './use-day-tags'
import { listTabs, nextTab, WIDE_LISTS } from './lists-view'
import './lists.css'

const tabId = (id: string) => `ls-tab-${id}`
const panelId = (id: string) => `ls-panel-${id}`

function useWide(box: RefObject<HTMLElement>): boolean {
  const [wide, setWide] = useState(false)
  useLayoutEffect(() => {
    const element = box.current
    if (!element || typeof ResizeObserver === 'undefined') {
      return
    }
    const observer = new ResizeObserver(() => setWide(element.clientWidth >= WIDE_LISTS))
    observer.observe(element)
    return () => observer.disconnect()
  }, [box])
  return wide
}

export function ListsPanel() {
  const { workspace, view, live, sim, map, changes, cursor, now, actions, required, panels, kernel, tags: foundTags } = useEditor()
  const tags = foundTags ?? NO_DAY_TAGS
  const [url, setUrl] = useUrlState()
  const { props, plugins } = useSlotContext()
  const t = useT()
  const box = useRef<HTMLElement>(null)
  const wide = useWide(box)
  const [tab, setTab] = useState('orders')
  const [query, setQuery] = useState('')
  const pluginPanels = activePlugins(kernel, plugins).flatMap((plugin) => (plugin.panels ?? []).map((panel) => ({ ...panel, key: `${plugin.id}.${panel.id}`, pluginId: plugin.id })))
  const tabs = listTabs(workspace, wide, pluginPanels.map((panel) => panel.key))
  const active = tabs.includes(tab) ? tab : tabs[0]
  const scenario = view.workspaceScenario
  const shownPlan = live.liveRoutes ? null : view.displayPlan
  const engineerRoutes = view.simMode ? null : live.liveRoutes
  const open = panels.bottom.open
  const ordersShown = wide || active === 'orders'
  const selectedTags = url.tags
  const filterTags = tags.enabled ? selectedTags : selectedTags.filter((tag) => !tag.startsWith('own:'))
  const orders = scenario === null ? [] : visibleOrders(scenario, shownPlan, map.queueFilter, required, query, filterTags, tags.index)
  const engineers = scenario === null ? [] : listedEngineers(scenario, view.workspacePlan, engineerRoutes, map.selectedEngineer, query, filterTags, tags.index).flatMap((place) => place.engineers)
  const tagRows = scenario === null ? [] : [
    ...(ordersShown ? scenario.orders.map((order) => orderRowTags(order, shownPlan, tags.index)) : []),
    ...(wide || active === 'engineers' ? scenario.engineers.map((engineer) => engineerRowTags(engineer, tags.index)) : []),
  ]
  const tagsForBar = availableTags(tagRows)
  const showTags = open && (ordersShown || active === 'engineers')
  const counts: Record<string, number> = { orders: orders.length, engineers: engineers.length, events: sim.events.length }
  const titleOf = (id: string) => {
    const panel = pluginPanels.find((item) => item.key === id)
    return panel ? t(panel.title) : t(id === 'schedule' ? 'ui.shell.dock.schedule' : `ui.shell.lists.${id}`)
  }
  const expandLabel = t(open ? 'ui.shell.lists.collapse' : 'ui.shell.lists.expand')

  const select = (id: string) => {
    setTab(id)
    if (!open) {
      panels.toggle('bottom')
    }
  }

  const onTabKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const next = nextTab(tabs, active, event.key)
    if (next === null) {
      return
    }
    event.preventDefault()
    select(next)
    document.getElementById(tabId(next))?.focus()
  }

  const pickFirst = () => {
    if (ordersShown && orders[0]) {
      map.selectOrder(orders[0].id)
    } else if (active === 'engineers' && engineers[0]) {
      map.selectEngineer(engineers[0].id)
    }
  }

  const content = (id: string): ReactNode => {
    if (scenario === null) {
      return null
    }
    if (id === 'orders') {
      return (
        <OrdersTable
          scenario={scenario}
          plan={shownPlan}
          filter={map.queueFilter}
          onFilter={map.setQueueFilter}
          query={query}
          selectedOrder={map.selectedOrder}
          onSelectOrder={map.selectOrder}
          onGoToOrder={map.focusOrder}
          changed={changes.changed}
          required={required}
          onToggleRequired={actions.togglePinned}
          selectedTags={filterTags}
          tagIndex={tags.index}
        />
      )
    }
    if (id === 'engineers') {
      return (
        <EngineerList
          scenario={scenario}
          plan={view.workspacePlan}
          now={now}
          onChange={actions.changeSettings}
          liveRoutes={engineerRoutes}
          selected={map.selectedEngineer}
          selectedOrder={map.selectedOrder}
          onSelect={map.selectEngineer}
          onSelectOrder={map.selectOrder}
          unavailable={view.simMode ? view.simView.unavailable : changes.unavailable}
          simStates={view.simMode ? view.simView.byId : cursor?.engineers ?? null}
          group={view.simMode ? view.simView.group : null}
          onGoToPlace={map.focusPlace}
          filter={map.engineerFilter}
          onFilter={map.setEngineerFilter}
          onHover={map.setHoverEngineer}
          expandSelected={false}
          query={query}
          selectedTags={filterTags}
          tagIndex={tags.index}
        />
      )
    }
    if (id === 'schedule') {
      return (
        <Maximizable className="sh-dock">
          <ScheduleDock />
        </Maximizable>
      )
    }
    if (id === 'events') {
      return <DayPanel />
    }
    const panel = pluginPanels.find((item) => item.key === id)
    return (
      panel && (
        <PluginBoundary key={panel.key} pluginId={panel.pluginId}>
          <panel.Component {...props} />
        </PluginBoundary>
      )
    )
  }

  return (
    <section ref={box} className={cx('ls-panel', open && 'open', showTags && 'has-tags')} aria-label={t('ui.shell.lists.label')}>
      <div className="ls-head">
        <div className="ls-tabs" role="tablist" aria-label={t('ui.shell.lists.tabs')}>
          {tabs.map((id) => (
            <button
              key={id}
              id={tabId(id)}
              type="button"
              role="tab"
              aria-selected={open && active === id}
              aria-controls={open ? panelId(id) : undefined}
              tabIndex={active === id ? 0 : -1}
              className={open && active === id ? 'on' : ''}
              onClick={() => select(id)}
              onKeyDown={onTabKey}
            >
              {titleOf(id)}
              {id in counts && <span className="n">{counts[id]}</span>}
            </button>
          ))}
        </div>
        <label className="ls-search">
          <span className="sr-only">{t('ui.shell.lists.search')}</span>
          <input type="search" value={query} aria-label={t('ui.shell.lists.search')} placeholder={t('ui.shell.lists.search')} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => event.key === 'Enter' && pickFirst()} />
        </label>
        <button type="button" className="ls-expand" aria-expanded={open} aria-label={expandLabel} title={expandLabel} onClick={() => panels.toggle('bottom')}>
          <svg viewBox="0 0 16 16" className="glyph" aria-hidden>
            <path d={open ? 'M4 10l4-4 4 4' : 'M4 6l4 4 4-4'} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </div>
      {showTags && <TagBar tags={tagsForBar} selected={selectedTags} onChange={(next) => setUrl((previous) => ({ ...previous, tags: next }))} />}
      {open && (
        <div className={cx('ls-body', wide && 'pair')} data-tab={active}>
          {wide && (
            <div className="ls-section orders" role="region" aria-label={t('ui.shell.lists.orders')}>
              {content('orders')}
            </div>
          )}
          <div key={active} id={panelId(active)} className={cx('ls-section', active)} role="tabpanel" aria-labelledby={tabId(active)}>
            {content(active)}
          </div>
        </div>
      )}
    </section>
  )
}
