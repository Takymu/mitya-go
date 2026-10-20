import { useContext, useEffect, useState, useSyncExternalStore } from 'react'

import { useObjectContextMenu } from '../shell/useObjectContextMenu'
import { cx } from '../classes'
import { useEngineerColor } from '../colors'
import { DataContext } from '../data/hooks'
import { matchesFilter, type EngineerFilter } from '../engineer-filter'
import { ordersById, placeLabel } from '../derive'
import { formatDuration, formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { query as kernelQuery } from '../kernel/client'
import { dayRange, STATUS_RU, type EngineerState } from '../sim'
import { useSlotContext } from '../slots/Slot'
import { startPlaces, type LatLon } from '../geo'
import type { CandidateRating, Engineer, Order, Plan, Route, Scenario } from '../types'
import { LockIcon } from '../components/common'
import { MiniSchedule } from '../components/MiniSchedule'
import { PLACE_TITLE, PlaceMark } from '../components/PlaceCard'
import { TransportIcon } from '../components/TransportIcon'
import { EngineerDetails, ratingScore, type ChangePlan } from '../components/Stage2Details'
import { byScore } from '../components/useJobCandidates'
import { TagChips } from './TagChips'
import { EMPTY_TAG_INDEX, engineerRowTags, matchesTagFilter, type TagIndex } from './tags-filter'
import './EngineerList.css'

interface EngineerListProps {
  scenario: Scenario
  plan: Plan | null
  now?: number | null
  onChange?: ChangePlan
  liveRoutes: Record<string, string[]> | null
  selected: string | null
  selectedOrder: string | null
  onSelect: (id: string | null) => void
  onSelectOrder: (id: string) => void
  simStates: Record<string, EngineerState> | null
  unavailable: Set<string>
  group: Set<string> | null
  onGoToPlace: (point: LatLon) => void
  filter: EngineerFilter
  onFilter: (filter: EngineerFilter) => void
  onHover: (id: string | null) => void
  expandSelected?: boolean
  query?: string
  selectedTags?: string[]
  tagIndex?: TagIndex
}

interface EngineerRouteProps {
  route: Route
  color: string
  orders: Record<string, Order>
  selectedOrder: string | null
  onSelectOrder: (id: string) => void
}

export function EngineerRoute({ route, color, orders, selectedOrder, onSelectOrder }: EngineerRouteProps) {
  const t = useT()

  return (
    <div className="eng-detail">
      <div className="eng-facts">
        {t('ui.planning.route.facts', { km: formatKm(route.distance_km), travel: formatDuration(route.travel_min), end: route.end_time })}
        {route.break && t('ui.planning.route.lunch', { start: route.break.start, end: route.break.finish })}
      </div>
      <ol className="stops">
        {route.stops.map((stop, i) => (
          <li key={stop.order_id}>
            <button type="button" data-context-kind="order" data-context-id={stop.order_id} className={cx('stop', stop.locked && 'locked', selectedOrder === stop.order_id && 'selected')} onClick={() => onSelectOrder(stop.order_id)}>
              <span className="stop-n" style={{ borderColor: color }}>
                {i + 1}
              </span>
              <span className="stop-t">{stop.start}</span>
              <span>{stop.order_id}</span>
              <span className="stop-where">{orders[stop.order_id]?.district}</span>
              {stop.locked && <LockIcon title={t('ui.planning.locked')} />}
              {stop.late_min > 0 && <span className="late">+{stop.late_min}</span>}
            </button>
          </li>
        ))}
      </ol>
    </div>
  )
}

type LiveRoutes = Record<string, string[]> | null

function visitCounter(plan: Plan | null, liveRoutes: LiveRoutes) {
  return (id: string) => (liveRoutes ? liveRoutes[id]?.length ?? 0 : plan?.routes.find((r) => r.engineer_id === id)?.stops.length ?? 0)
}

function matchesEngineerQuery(engineer: Engineer, query: string): boolean {
  const text = query.trim().toLowerCase()
  return text === '' || `${engineer.id} ${engineer.name}`.toLowerCase().includes(text)
}

export function listedEngineers(
  scenario: Scenario,
  plan: Plan | null,
  liveRoutes: LiveRoutes,
  selected: string | null,
  query: string,
  selectedTags: string[] = [],
  tagIndex: TagIndex = EMPTY_TAG_INDEX,
) {
  const visitsOf = visitCounter(plan, liveRoutes)
  const listed = (engineer: Engineer) =>
    (!engineer.reserve || visitsOf(engineer.id) > 0 || engineer.id === selected) &&
    matchesEngineerQuery(engineer, query) &&
    matchesTagFilter(engineerRowTags(engineer, tagIndex), selectedTags)
  return startPlaces(scenario)
    .map((place) => ({ ...place, engineers: place.engineers.filter(listed) }))
    .filter((place) => place.engineers.length > 0)
}

function useRatingSource(plan: Plan | null): { dayId: string | null; kernel: boolean } {
  const { props, kernel: features } = useSlotContext()
  const dayId = plan?.scenario_id ?? props.dayId
  return { dayId, kernel: plan?.params?.travel_model === 'kernel' || (plan === null && dayId !== null && features.enabled('rating')) }
}

function useKernelRatings(plan: Plan | null, ids: string[]): Record<string, CandidateRating> {
  const store = useContext(DataContext)
  const revision = useSyncExternalStore(store.subscribeRevision, store.revision, store.revision)
  const [ratings, setRatings] = useState<Record<string, CandidateRating>>({})
  const { dayId, kernel } = useRatingSource(plan)
  const key = JSON.stringify(ids)
  useEffect(() => {
    if (!kernel || dayId === null) {
      return
    }
    let active = true
    setRatings({})
    const ask = (id: string) => kernelQuery<CandidateRating>('rating.engineer', { day_id: dayId, ...(plan ? { plan_id: plan.id } : {}), engineer_id: id }).then((rating) => [id, rating] as const)
    void Promise.allSettled(ids.map(ask)).then((answers) => {
      if (active) {
        setRatings(Object.fromEntries(answers.flatMap((answer) => (answer.status === 'fulfilled' ? [answer.value] : []))))
      }
    })
    return () => {
      active = false
    }
  }, [kernel, dayId, plan?.id, key, revision])
  return ratings
}

function RatingShort({ engineer, plan, computed }: { engineer: Engineer; plan: Plan | null; computed: CandidateRating | undefined }) {
  const t = useT()
  const { kernel } = useRatingSource(plan)
  if (kernel && !computed) {
    return null
  }
  const count = kernel ? computed!.count : engineer.rating_count ?? 0
  const score = kernel ? computed!.score : engineer.rating_score ?? 0
  const tier = kernel ? computed!.tier : undefined
  const rating = count === 0
    ? t('ui.planning.rating.none')
    : tier
      ? t('ui.planning.rating.line', { score: ratingScore(score), count, tier: t(`ui.planning.rating.tier.${tier}`) })
      : t('ui.planning.rating.short', { score: ratingScore(score), count })

  return <span>{engineer.reserve ? t('ui.planning.engineers.reserve', { rating }) : rating}</span>
}

export function EngineerList({
  scenario,
  plan,
  now = null,
  onChange,
  liveRoutes,
  selected,
  selectedOrder,
  onSelect,
  onSelectOrder,
  simStates,
  unavailable,
  group,
  onGoToPlace,
  filter,
  onHover,
  expandSelected = true,
  query = '',
  selectedTags = [],
  tagIndex = EMPTY_TAG_INDEX,
}: EngineerListProps) {
  const t = useT()
  const context = useObjectContextMenu()
  const ids = scenario.engineers.map((e) => e.id)
  const colorOf = useEngineerColor()
  const orders = ordersById(scenario)
  const visitsOf = visitCounter(plan, liveRoutes)
  const total = scenario.engineers.filter((engineer) => !engineer.reserve || visitsOf(engineer.id) > 0).length
  const used = scenario.engineers.filter((e) => visitsOf(e.id) > 0).length
  const range = dayRange(scenario, plan?.routes ?? [])
  const places = listedEngineers(scenario, plan, liveRoutes, selected, query, selectedTags, tagIndex)
  const ratings = useKernelRatings(plan, ids)
  const ratingFirst = plan?.params?.objective === 'rating_priority'
  const ordered = (engineers: Engineer[]) =>
    (ratingFirst ? byScore(engineers, (engineer) => ratings[engineer.id]?.score ?? engineer.rating_score) : [...engineers])
      .sort((a, b) => Number(unavailable.has(a.id)) - Number(unavailable.has(b.id)))

  const renderEngineer = (engineer: Engineer) => {
    const route = plan?.routes.find((r) => r.engineer_id === engineer.id)
    const visits = visitsOf(engineer.id)
    const frozen = route?.stops.some((s) => s.locked) ?? false
    const off = unavailable.has(engineer.id)
    const state = simStates?.[engineer.id]
    const isSelected = selected === engineer.id
    const color = colorOf(engineer.id)
    const filteredOut = !matchesFilter(engineer, filter)
    const isOut = Boolean(group && !group.has(engineer.id)) || filteredOut
    return (
      <li
        key={engineer.id}
        className={cx('eng', isSelected && 'selected', off && 'off', !visits && 'idle', isOut && 'out')}
        onMouseEnter={() => onHover(engineer.id)}
        onMouseLeave={() => onHover(null)}
        onFocus={() => onHover(engineer.id)}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
            onHover(null)
          }
        }}
      >
        <button type="button" data-context-kind="engineer" data-context-id={engineer.id} className="eng-row" onClick={() => onSelect(isSelected && expandSelected ? null : engineer.id)} aria-expanded={expandSelected ? isSelected : undefined}>
          <i className="eng-dot" style={{ background: visits ? color : 'transparent', borderColor: color }} />
          <span className="eng-main">
            <span className="eng-name">
              <span className="eng-name-text">{engineer.name}</span>
              {frozen && <LockIcon title={t('ui.planning.engineers.frozen')} />}
            </span>
            <span className="eng-kind">
              <TransportIcon transport={engineer.transport} />
              <RatingShort engineer={engineer} plan={plan} computed={ratings[engineer.id]} />
              <TagChips tags={engineerRowTags(engineer, tagIndex)} className="eng-row-tags" />
            </span>
          </span>
          <span className="eng-state">
            {state ? <span className={`status s-${state.status}`} title={state.activity}>{STATUS_RU[state.status]}</span> : off && <span className="eng-tag">{t('ui.planning.engineers.off')}</span>}
          </span>
          <span className="eng-load">
            <MiniSchedule engineer={engineer} route={liveRoutes ? undefined : route} range={range} color={color} />
            <span className="eng-shift">{t('ui.planning.shift', { start: engineer.shift_start, end: engineer.shift_end })}</span>
          </span>
          <span className="eng-visits" title={t(state ? 'ui.planning.engineers.doneOf' : 'ui.planning.engineers.visits')}>
            {state ? `${state.done}/${state.total}` : visits || 0}
          </span>
        </button>
        {isSelected && expandSelected && plan && <EngineerDetails engineer={engineer} plan={plan} now={now} onChange={onChange} />}
        {isSelected && expandSelected && route && route.stops.length > 0 && (
          <EngineerRoute route={route} color={color} orders={orders} selectedOrder={selectedOrder} onSelectOrder={onSelectOrder} />
        )}
      </li>
    )
  }

  return (
    <div className="panel engineers" {...context.handlers}>
      {context.menu}
      <div className="panel-head">
        <h2 className="eng-count">{plan || liveRoutes ? t('ui.planning.engineers.used', { used, total }) : total}</h2>
      </div>
      <ul className="panel-scroll">
        {places.map((place) => [
          <li key={`place-${place.key}`} className="eng-place">
            <PlaceMark kind={place.kind} />
            <span className="eng-place-kind">{PLACE_TITLE[place.kind]}</span>
            {place.point ? (
              <button type="button" className="oc-link eng-place-link" title={place.address} onClick={() => onGoToPlace(place.point!)}>
                {placeLabel(place.address)}
              </button>
            ) : (
              <span className="eng-place-link">{placeLabel(place.address)}</span>
            )}
            <span className="muted">{place.engineers.length}</span>
          </li>,
          ...ordered(place.engineers).map(renderEngineer),
        ])}
      </ul>
    </div>
  )
}
