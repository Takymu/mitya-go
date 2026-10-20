import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react'
import { ChevronDown, ChevronUp, Maximize2, Minimize2 } from 'lucide-react'

import { cx } from '../classes'
import { useCommand } from '../commands/registry'
import { DayPanel } from '../day/DayPanel'
import { RECOVERY_TAB, subscribeRecovery, takeRecoveryRequest } from '../plugins/recommendations/affected'
import { useDayMode } from '../day/day-mode'
import { FieldData } from '../day/FieldData'
import { realEngineerStates } from '../day/real-day'
import { useRealDay } from '../day/use-real-day'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { STATUS_RU, type SimStatus } from '../sim'
import { useUrlState } from '../state/useUrlState'
import { activePlugins } from '../slots/registry'
import { PluginBoundary, useSlotContext } from '../slots/Slot'
import { ScheduleDock } from '../workspaces/ScheduleDock'
import { EngineerList, listedEngineers } from './EngineerList'
import { OrderQuickFilters, OrdersTable, visibleOrders } from './OrdersTable'
import { TagBar } from './TagBar'
import { availableHeight } from './ListsResize'
import { availableTags, engineerFilterFromTags, engineerFilterTags, engineerRowTags, orderRowTags } from './tags-filter'
import { NO_DAY_TAGS } from './use-day-tags'
import { listTabs, nextTab, WIDE_LISTS } from './lists-view'
import './lists.css'

function realUnavailable(states: ReturnType<typeof realEngineerStates> | null): Set<string> {
  return new Set(Object.values(states ?? {}).filter((state) => state.status === 'unavailable').map((state) => state.engineerId))
}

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
  const { workspace, view, live, sim, map, changes, cursor, now, actions, required, panels, kernel, kernelDay, tags: foundTags } = useEditor()
  const tags = foundTags ?? NO_DAY_TAGS
  const [url, setUrl] = useUrlState()
  const { props, plugins } = useSlotContext()
  const t = useT()
  const dayMode = useDayMode(kernel)
  const mode = kernelDay ? dayMode : 'simulation'
  const real = useRealDay()
  const realStates = real.active && real.state === 'ready' && real.day !== null ? realEngineerStates(real.day, real.field, view.workspacePlan?.routes) : null
  const box = useRef<HTMLElement>(null)
  const wide = useWide(box)
  const [tab, setTab] = useState('orders')
  const [query, setQuery] = useState('')
  const [dragOrder, setDragOrder] = useState<string | null>(null)
  const [dragRefusal, setDragRefusal] = useState('')
  const pluginPanels = activePlugins(kernel, plugins).filter((plugin) => plugin.id !== 'recommendations' || (props.dayId !== null && props.planId !== null)).flatMap((plugin) =>
    (plugin.panels ?? [])
      .filter((panel) => panel.workspaces === undefined || panel.workspaces.includes(workspace))
      .map((panel) => ({ ...panel, key: `${plugin.id}.${panel.id}`, pluginId: plugin.id })),
  )
  const tabs = listTabs(workspace, wide, pluginPanels.map((panel) => panel.key), mode === 'execution')
  const active = tabs.includes(tab) ? tab : tabs[0]
  const paired = wide && active !== 'orders'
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
    ...scenario.orders.map((order) => orderRowTags(order, shownPlan, tags.index)),
    ...scenario.engineers.map((engineer) => engineerRowTags(engineer, tags.index)),
  ]
  const statusFilter = view.simMode ? view.simView.statusFilter : null
  const tagsForBar = availableTags([
    ...tagRows,
    ...(view.simMode ? [(Object.keys(STATUS_RU) as SimStatus[]).map((status) => ({ token: `status:engineer-${status}`, group: 'status' as const, label: STATUS_RU[status] }))] : []),
  ])
  const sharedFilters = [...new Set([...filterTags, ...engineerFilterTags(map.engineerFilter), ...(statusFilter ? [`status:engineer-${statusFilter}`] : [])])]
  const changeFilters = (next: string[]) => {
    const status = next.filter((token) => token.startsWith('status:engineer-')).at(-1)?.slice('status:engineer-'.length) as SimStatus | undefined
    const nextTags = next.filter((token) => !token.startsWith('status:engineer-'))
    setUrl((previous) => ({ ...previous, tags: nextTags }))
    map.setEngineerFilter(engineerFilterFromTags(nextTags))
    if (view.simMode) {
      view.simView.setStatusFilter(status ?? null)
    }
  }
  const showTags = open && scenario !== null
  const dragSchedule = dragOrder !== null && active !== 'schedule'
  const counts: Record<string, number> = { orders: orders.length, engineers: engineers.length, events: sim.events.length }
  const titleOf = (id: string) => {
    const panel = pluginPanels.find((item) => item.key === id)
    return panel ? t(panel.title) : t(id === 'schedule' ? 'ui.shell.dock.schedule' : `ui.shell.lists.${id}`)
  }
  const expandLabel = t(open ? 'ui.shell.lists.collapse' : 'ui.shell.lists.expand')
  const openRecovery = useCallback(() => {
    if (workspace !== 'planning' || !takeRecoveryRequest()) {
      return
    }
    setTab(RECOVERY_TAB)
    if (!open) {
      panels.toggle('bottom')
    }
  }, [workspace, open, panels])

  useEffect(() => subscribeRecovery(openRecovery), [openRecovery])
  useEffect(openRecovery, [openRecovery])

  const select = (id: string) => {
    setTab(id)
    if (!open) {
      panels.toggle('bottom')
    }
  }

  useCommand({
    id: 'shell.lists.order',
    title: t('ui.map.context.list'),
    run: (id) => {
      if (typeof id !== 'string') {
        return
      }
      map.selectOrder(id)
      map.setQueueFilter('all')
      changeFilters([])
      setQuery('')
      select('orders')
      requestAnimationFrame(() => {
        const row = box.current?.querySelector<HTMLElement>('.ls-section.orders .ls-row[aria-current="true"]')
        row?.scrollIntoView({ block: 'nearest' })
        row?.focus({ preventScroll: true })
      })
    },
  })

  useEffect(() => {
    if (workspace !== 'day' || view.simView.form !== 'urgent_order') {
      return
    }
    if (active !== 'events') {
      setTab('events')
    }
    if (!open) {
      panels.toggle('bottom')
    }
  }, [workspace, view.simView.form, active, open, panels.toggle])

  const selectOrder = (id: string) => {
    map.selectOrder(id)
    if (!panels.right.open) {
      panels.toggle('right')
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
      selectOrder(orders[0].id)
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
          query={query}
          selectedOrder={map.selectedOrder}
          onSelectOrder={selectOrder}
          onGoToOrder={map.focusOrder}
          changed={changes.changed}
          required={required}
          onToggleRequired={actions.togglePinned}
          selectedTags={filterTags}
          tagIndex={tags.index}
          draggingOrder={dragOrder}
          onDragOrder={(orderId) => {
            if (orderId !== null) {
              setDragRefusal('')
            }
            setDragOrder(orderId)
          }}
          onHoverEngineer={map.setHoverEngineer}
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
          onSelectOrder={selectOrder}
          unavailable={view.simMode ? view.simView.unavailable : real.active ? realUnavailable(realStates) : changes.unavailable}
          simStates={view.simMode ? view.simView.byId : real.active ? realStates : cursor?.engineers ?? null}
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
      return <ScheduleDock draggingOrder={dragOrder} onOrderDragEnd={() => setDragOrder(null)} onRefusal={dragSchedule ? setDragRefusal : undefined} />
    }
    if (id === 'events') {
      return <DayPanel />
    }
    if (id === 'field') {
      return <FieldData />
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
        {open && <ListsMaximize key={workspace} box={box} />}
        <button type="button" className="ls-expand" aria-expanded={open} aria-label={expandLabel} title={expandLabel} onClick={() => panels.toggle('bottom')}>
          {open ? <ChevronUp className="glyph" strokeWidth="var(--line-2)" aria-hidden /> : <ChevronDown className="glyph" strokeWidth="var(--line-2)" aria-hidden />}
        </button>
      </div>
      {showTags && (
        <TagBar tags={tagsForBar} selected={sharedFilters} onChange={changeFilters}>
          {active === 'orders' && <OrderQuickFilters scenario={scenario} plan={shownPlan} filter={map.queueFilter} required={required} query={query} selectedTags={filterTags} tagIndex={tags.index} onFilter={map.setQueueFilter} />}
        </TagBar>
      )}
      {open && (
        <div className={cx('ls-body', paired && 'pair')} data-tab={active}>
          {paired && (
            <div className="ls-section orders" role="region" aria-label={t('ui.shell.lists.orders')}>
              {content('orders')}
            </div>
          )}
          <div key={active} id={panelId(active)} className={cx('ls-section', active)} role="tabpanel" aria-labelledby={tabId(active)}>
            {content(active)}
          </div>
          {dragSchedule && <div className="ls-drag-layer">{content('schedule')}</div>}
          {!dragSchedule && dragRefusal && (
            <div className="ls-drag-refusal" role="status">
              <span>{dragRefusal}</span>
              <button type="button" className="ghost small" onClick={() => setDragRefusal('')}>{t('ui.planning.schedule.close')}</button>
            </div>
          )}
        </div>
      )}
    </section>
  )
}

function ListsMaximize({ box }: { box: RefObject<HTMLElement> }) {
  const { panels } = useEditor()
  const t = useT()
  const [maximized, setMaximized] = useState(false)
  const previousHeight = useRef(panels.bottom.size)
  const resize = panels.resize

  useLayoutEffect(() => {
    const center = box.current?.parentElement
    if (!maximized || !center) {
      return
    }
    const measure = () => resize('bottom', availableHeight(center))
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(center)
    return () => {
      observer.disconnect()
      resize('bottom', previousHeight.current)
    }
  }, [box, maximized, resize])

  const label = t(maximized ? 'ui.shell.view.restore' : 'ui.shell.view.maximize')
  const toggle = () => {
    if (!maximized) {
      previousHeight.current = panels.bottom.size
    }
    setMaximized(!maximized)
  }
  useCommand({ id: 'shell.panel.bottom.maximize', title: label, hotkey: 'Ctrl+Alt+KeyJ', run: toggle })
  return (
    <button type="button" className="ls-expand ls-maximize" aria-label={label} title={`${label} (Ctrl+Alt+J)`} aria-keyshortcuts="Control+Alt+J" aria-pressed={maximized} onClick={toggle}>
      {maximized ? <Minimize2 className="glyph" strokeWidth="var(--line-2)" aria-hidden /> : <Maximize2 className="glyph" strokeWidth="var(--line-2)" aria-hidden />}
    </button>
  )
}
