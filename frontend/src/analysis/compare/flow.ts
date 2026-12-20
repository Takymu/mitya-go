import { displayAddress } from '../../derive'
import { minutes } from '../../time'
import type { Order, Plan, Scenario, Stop } from '../../types'

export const UNPLACED = ''
export const SHIFT_MIN = 15
export const ROW_MIN = 30
export const ROW_GAP = 6
export const UNIT_MAX = 12

export interface OrderVisit {
  engineer: string
  stop: Stop
}

export interface OrderMove {
  id: string
  externalId: string
  address: string
  district: string
  window: string
  work: string
  emergency: boolean
  before: OrderVisit | null
  after: OrderVisit | null
  from: string
  to: string
  changed: boolean
  shifted: boolean
}

export interface FlowBand {
  from: string
  to: string
  orders: string[]
}

export interface EngineerNode {
  id: string
  before: number
  after: number
  beforeEmergencies: number
  afterEmergencies: number
  beforeKm: number
  afterKm: number
  beforeEnd: string | null
  afterEnd: string | null
  beforeTravel: number
  afterTravel: number
  beforeWork: number
  afterWork: number
}

export interface PlanTotals {
  emergencies: number
  orders: number
  engineers: number
  km: number
}

export interface FlowModel {
  bands: FlowBand[]
  orders: OrderMove[]
  changed: OrderMove[]
  nodes: EngineerNode[]
  rows: string[]
  sourceCount: Record<string, number>
  targetCount: Record<string, number>
  totals: { before: PlanTotals; after: PlanTotals }
}

export interface PairView {
  from: string
  to: string
  source: EngineerNode | null
  target: EngineerNode | null
  sourceToTarget: OrderMove[]
  targetToSource: OrderMove[]
  sourceKept: OrderMove[]
  targetKept: OrderMove[]
  sourceShifted: OrderMove[]
  targetShifted: OrderMove[]
  sourceGained: OrderMove[]
  sourceLost: OrderMove[]
  targetGained: OrderMove[]
  targetLost: OrderMove[]
}

export interface NodeBox {
  id: string
  top: number
  height: number
  before: number
  after: number
}

export interface Ribbon {
  band: FlowBand
  y0: number
  y1: number
  width: number
}

export interface FlowLayout {
  unit: number
  height: number
  nodes: NodeBox[]
  ribbons: Ribbon[]
}

export interface EngineerSelection {
  from: string | null
  to: string | null
}

export function visibleFlow(model: FlowModel, selection: EngineerSelection): FlowModel {
  if (selection.from === null && selection.to === null) {
    return model
  }
  const bands = model.bands.filter((band) =>
    (selection.from === null || band.from === selection.from) &&
    (selection.to === null || band.to === selection.to),
  )
  const ids = new Set(bands.flatMap((band) => [band.from, band.to]))
  if (selection.from !== null) ids.add(selection.from)
  if (selection.to !== null) ids.add(selection.to)
  const sourceCount: Record<string, number> = {}
  const targetCount: Record<string, number> = {}
  for (const band of bands) {
    sourceCount[band.from] = (sourceCount[band.from] ?? 0) + band.orders.length
    targetCount[band.to] = (targetCount[band.to] ?? 0) + band.orders.length
  }
  return { ...model, bands, rows: model.rows.filter((id) => ids.has(id)), nodes: model.nodes.filter((node) => ids.has(node.id)), sourceCount, targetCount }
}

export function visitsOf(plan: Plan): Map<string, OrderVisit> {
  const visits = new Map<string, OrderVisit>()
  for (const route of plan.routes) {
    for (const stop of route.stops) {
      visits.set(stop.order_id, { engineer: route.engineer_id, stop })
    }
  }
  return visits
}

function eventOrders(plan: Plan): Partial<Order>[] {
  const events = [...(plan.event_history ?? []), ...(plan.event ? [plan.event] : [])]
  return events.flatMap((event) => ('order' in event ? [event.order] : []))
}

export function orderLookup(scenario: Scenario, plans: Plan[]): Map<string, Partial<Order>> {
  const lookup = new Map<string, Partial<Order>>(scenario.orders.map((order) => [order.id, order]))
  for (const order of plans.flatMap(eventOrders)) {
    if (order.id && !lookup.has(order.id)) {
      lookup.set(order.id, order)
    }
  }
  return lookup
}

function orderIds(before: Plan, after: Plan): string[] {
  const ids = new Set<string>()
  for (const plan of [before, after]) {
    plan.routes.forEach((route) => route.stops.forEach((stop) => ids.add(stop.order_id)))
    plan.unassigned.forEach((item) => ids.add(item.order_id))
  }
  return [...ids].sort()
}

function isEmergency(order: Partial<Order> | undefined): boolean {
  return order?.priority === 'urgent'
}

function moveOf(id: string, lookup: Map<string, Partial<Order>>, visitsBefore: Map<string, OrderVisit>, visitsAfter: Map<string, OrderVisit>, unassignedBefore: Set<string>, unassignedAfter: Set<string>): OrderMove {
  const order = lookup.get(id)
  const was = visitsBefore.get(id) ?? null
  const now = visitsAfter.get(id) ?? null
  const from = was?.engineer ?? UNPLACED
  const to = now?.engineer ?? UNPLACED
  const shifted = Boolean(was && now && from === to && Math.abs(minutes(now.stop.start) - minutes(was.stop.start)) >= SHIFT_MIN)
  const presentBefore = was !== null || unassignedBefore.has(id)
  const presentAfter = now !== null || unassignedAfter.has(id)
  return {
    id,
    externalId: order?.external_id ?? '',
    address: order?.address ? displayAddress(order.address) : id,
    district: order?.district ?? '',
    window: order?.window_start && order.window_end ? `${order.window_start}-${order.window_end}` : '',
    work: order?.work_type ?? '',
    emergency: isEmergency(order),
    before: was,
    after: now,
    from,
    to,
    changed: !presentBefore || !presentAfter || from !== to || shifted || Boolean(was && now && was.stop.seq !== now.stop.seq),
    shifted,
  }
}

function bandsOf(orders: OrderMove[]): FlowBand[] {
  const grouped = new Map<string, FlowBand>()
  for (const order of orders) {
    const key = `${order.from}>${order.to}`
    const band = grouped.get(key) ?? { from: order.from, to: order.to, orders: [] }
    band.orders.push(order.id)
    grouped.set(key, band)
  }
  return [...grouped.values()]
}

const countBands = (bands: FlowBand[], side: 'from' | 'to'): Record<string, number> => {
  const result: Record<string, number> = {}
  for (const band of bands) {
    result[band[side]] = (result[band[side]] ?? 0) + band.orders.length
  }
  return result
}

const totalsOf = (plan: Plan): PlanTotals => ({
  emergencies: plan.metrics.urgent_assigned,
  orders: plan.metrics.assigned,
  engineers: plan.metrics.engineers_used,
  km: plan.metrics.distance_total_km,
})

function emergenciesOn(visits: Map<string, OrderVisit>, lookup: Map<string, Partial<Order>>): Record<string, number> {
  const result: Record<string, number> = {}
  for (const visit of visits.values()) {
    if (isEmergency(lookup.get(visit.stop.order_id))) {
      result[visit.engineer] = (result[visit.engineer] ?? 0) + 1
    }
  }
  return result
}

function routeOf(plan: Plan, engineerId: string) {
  return plan.routes.find((route) => route.engineer_id === engineerId)
}

function nodeOf(engineerId: string, before: Plan, after: Plan, visitsBefore: Map<string, OrderVisit>, visitsAfter: Map<string, OrderVisit>, lookup: Map<string, Partial<Order>>): EngineerNode {
  const routeBefore = routeOf(before, engineerId)
  const routeAfter = routeOf(after, engineerId)
  const emergencyBefore = emergenciesOn(visitsBefore, lookup)[engineerId] ?? 0
  const emergencyAfter = emergenciesOn(visitsAfter, lookup)[engineerId] ?? 0
  return {
    id: engineerId,
    before: routeBefore?.stops.length ?? 0,
    after: routeAfter?.stops.length ?? 0,
    beforeEmergencies: emergencyBefore,
    afterEmergencies: emergencyAfter,
    beforeKm: before.metrics.distance_by_engineer[engineerId] ?? routeBefore?.distance_km ?? 0,
    afterKm: after.metrics.distance_by_engineer[engineerId] ?? routeAfter?.distance_km ?? 0,
    beforeEnd: routeBefore?.stops.length ? routeBefore.end_time : null,
    afterEnd: routeAfter?.stops.length ? routeAfter.end_time : null,
    beforeTravel: routeBefore?.travel_min ?? 0,
    afterTravel: routeAfter?.travel_min ?? 0,
    beforeWork: routeBefore?.work_min ?? 0,
    afterWork: routeAfter?.work_min ?? 0,
  }
}

function engineerIdsOf(scenario: Scenario, before: Plan, after: Plan, bands: FlowBand[]): string[] {
  const ids = new Set(scenario.engineers.map((engineer) => engineer.id))
  for (const plan of [before, after]) {
    plan.routes.forEach((route) => ids.add(route.engineer_id))
  }
  const needsUnplaced = bands.some((band) => band.from === UNPLACED || band.to === UNPLACED)
  return [...ids, ...(needsUnplaced ? [UNPLACED] : [])]
}

export function buildFlowModel(before: Plan, after: Plan, scenario: Scenario): FlowModel {
  const lookup = orderLookup(scenario, [before, after])
  const visitsBefore = visitsOf(before)
  const visitsAfter = visitsOf(after)
  const unassignedBefore = new Set(before.unassigned.map((item) => item.order_id).filter((id) => !visitsBefore.has(id)))
  const unassignedAfter = new Set(after.unassigned.map((item) => item.order_id).filter((id) => !visitsAfter.has(id)))
  const orders = orderIds(before, after).map((id) => moveOf(id, lookup, visitsBefore, visitsAfter, unassignedBefore, unassignedAfter))
  const bands = bandsOf(orders)
  const ids = engineerIdsOf(scenario, before, after, bands)
  const rows = [...ids].sort((a, b) => a === UNPLACED ? 1 : b === UNPLACED ? -1 : a.localeCompare(b))
  const sourceCount = countBands(bands, 'from')
  const targetCount = countBands(bands, 'to')
  const nodes = rows.map((id) => {
    const node = nodeOf(id, before, after, visitsBefore, visitsAfter, lookup)
    return { ...node, before: sourceCount[id] ?? 0, after: targetCount[id] ?? 0 }
  })

  return {
    bands,
    orders,
    changed: orders.filter((order) => order.changed),
    nodes,
    rows,
    sourceCount,
    targetCount,
    totals: { before: totalsOf(before), after: totalsOf(after) },
  }
}

export function pairView(model: FlowModel, from: string, to: string): PairView {
  const keptBy = (id: string) => model.orders.filter((order) => order.from === id && order.to === id)
  const sourceKept = keptBy(from)
  const targetKept = from === to ? sourceKept : keptBy(to)
  return {
    from,
    to,
    source: model.nodes.find((node) => node.id === from) ?? null,
    target: model.nodes.find((node) => node.id === to) ?? null,
    sourceToTarget: model.orders.filter((order) => order.from === from && order.to === to),
    targetToSource: model.orders.filter((order) => order.from === to && order.to === from),
    sourceKept,
    targetKept,
    sourceShifted: sourceKept.filter((order) => order.shifted),
    targetShifted: targetKept.filter((order) => order.shifted),
    sourceGained: model.orders.filter((order) => order.from !== from && order.from !== to && order.from !== UNPLACED && order.to === from),
    sourceLost: model.orders.filter((order) => order.from === from && order.to !== from && order.to !== to && order.to !== UNPLACED),
    targetGained: model.orders.filter((order) => order.from !== from && order.from !== to && order.from !== UNPLACED && order.to === to),
    targetLost: model.orders.filter((order) => order.from === to && order.to !== from && order.to !== to && order.to !== UNPLACED),
  }
}

export function mostChanged(model: FlowModel): { from: string; to: string } | null {
  const moved = model.bands
    .filter((band) => band.from !== band.to && band.from !== UNPLACED && band.to !== UNPLACED)
    .sort((x, y) => y.orders.length - x.orders.length || x.from.localeCompare(y.from) || x.to.localeCompare(y.to))
  const first = moved[0]
  if (first) {
    return { from: first.from, to: first.to }
  }
  const any = model.bands.filter((band) => band.from !== band.to).sort((x, y) => y.orders.length - x.orders.length)[0]
  return any ? { from: any.from, to: any.to } : null
}

export function bandOfOrder(model: FlowModel, orderId: string): { from: string; to: string } | null {
  const order = model.orders.find((item) => item.id === orderId)
  return order ? { from: order.from, to: order.to } : null
}

export function orderMatches(model: FlowModel, query: string): OrderMove[] {
  const needle = query.trim().toLocaleLowerCase()
  if (!needle) {
    return []
  }
  return model.orders.filter((order) => order.id.toLocaleLowerCase().includes(needle) || order.externalId.toLocaleLowerCase().includes(needle))
}

export function sortOrders(orders: OrderMove[]): OrderMove[] {
  return [...orders].sort((x, y) => {
    const changed = Number(y.changed) - Number(x.changed)
    if (changed !== 0) {
      return changed
    }
    const emergency = Number(y.emergency) - Number(x.emergency)
    return emergency !== 0 ? emergency : x.id.localeCompare(y.id)
  })
}

export function crossings(rows: string[], bands: FlowBand[]): number {
  const rank = new Map(rows.map((id, index) => [id, index]))
  const placed = bands.filter((band) => rank.has(band.from) && rank.has(band.to))
  let total = 0
  for (let i = 0; i < placed.length; i++) {
    for (let j = i + 1; j < placed.length; j++) {
      const dFrom = rank.get(placed[i].from)! - rank.get(placed[j].from)!
      const dTo = rank.get(placed[i].to)! - rank.get(placed[j].to)!
      if (dFrom * dTo < 0) {
        total += placed[i].orders.length * placed[j].orders.length
      }
    }
  }
  return total
}

function barycenterPass(rows: string[], bands: FlowBand[]): string[] {
  const rank = new Map(rows.map((id, index) => [id, index]))
  const sum = new Map<string, number>()
  const weight = new Map<string, number>()
  const add = (id: string, position: number, count: number) => {
    sum.set(id, (sum.get(id) ?? 0) + position * count)
    weight.set(id, (weight.get(id) ?? 0) + count)
  }
  for (const band of bands) {
    if (rank.has(band.from) && rank.has(band.to)) {
      add(band.from, rank.get(band.to)!, band.orders.length)
      add(band.to, rank.get(band.from)!, band.orders.length)
    }
  }
  const center = (id: string) => (weight.get(id) ? (sum.get(id)! / weight.get(id)! + rank.get(id)!) / 2 : rank.get(id)!)
  return [...rows].sort((x, y) => center(x) - center(y) || rank.get(x)! - rank.get(y)!)
}

function swapPass(rows: string[], bands: FlowBand[], score: number): [string[], number] {
  let best = rows
  let bestScore = score
  for (let i = 0; i + 1 < best.length; i++) {
    const next = [...best]
    const swap = next[i]
    next[i] = next[i + 1]
    next[i + 1] = swap
    const nextScore = crossings(next, bands)
    if (nextScore < bestScore) {
      best = next
      bestScore = nextScore
    }
  }
  return [best, bestScore]
}

function orderComponent(ids: string[], bands: FlowBand[]): string[] {
  let best = [...ids].sort()
  let bestScore = crossings(best, bands)
  let current = best
  for (let pass = 0; pass < 8; pass++) {
    current = barycenterPass(current, bands)
    const score = crossings(current, bands)
    if (score < bestScore) {
      best = current
      bestScore = score
    }
  }
  for (let pass = 0; pass < 2 * best.length; pass++) {
    const [next, nextScore] = swapPass(best, bands, bestScore)
    if (nextScore >= bestScore) {
      break
    }
    best = next
    bestScore = nextScore
  }
  return best
}

function components(ids: string[], bands: FlowBand[]): string[][] {
  const parent = new Map(ids.map((id) => [id, id]))
  const root = (id: string): string => {
    const owner = parent.get(id)
    return owner === undefined || owner === id ? id : root(owner)
  }
  for (const band of bands) {
    if (parent.has(band.from) && parent.has(band.to)) {
      parent.set(root(band.from), root(band.to))
    }
  }
  const groups = new Map<string, string[]>()
  for (const id of [...ids].sort()) {
    const owner = root(id)
    groups.set(owner, [...(groups.get(owner) ?? []), id])
  }
  return [...groups.values()]
}

export function orderRows(ids: string[], bands: FlowBand[]): string[] {
  const unplaced = ids.filter((id) => id === UNPLACED)
  const rows = components(ids.filter((id) => id !== UNPLACED), bands).flatMap((group) => {
    const members = new Set(group)
    return orderComponent(group, bands.filter((band) => members.has(band.from) && members.has(band.to)))
  })
  return [...rows, ...unplaced]
}

export function unitFor(model: FlowModel, target: number, rowGap = ROW_GAP, rowMin = ROW_MIN): number {
  const heightAt = (unit: number) => {
    const rows = model.rows.reduce((total, id) => total + Math.max(rowMin, Math.max(model.sourceCount[id] ?? 0, model.targetCount[id] ?? 0) * unit), 0)
    return rows + Math.max(0, model.rows.length - 1) * rowGap
  }
  let low = 0.5
  let high = UNIT_MAX
  for (let step = 0; step < 24; step++) {
    const middle = (low + high) / 2
    if (heightAt(middle) <= target) {
      low = middle
    } else {
      high = middle
    }
  }
  return low
}

export function layoutFlow(model: FlowModel, unit: number, rowMin = ROW_MIN, rowGap = ROW_GAP): FlowLayout {
  const rank = new Map(model.rows.map((id, index) => [id, index]))
  const nodes: NodeBox[] = []
  let top = 0
  for (const id of model.rows) {
    const before = model.sourceCount[id] ?? 0
    const after = model.targetCount[id] ?? 0
    const height = Math.max(rowMin, Math.max(before, after) * unit)
    nodes.push({ id, top, height, before, after })
    top += height + rowGap
  }
  const nodeTop = new Map(nodes.map((node) => [node.id, node.top]))
  const y0 = new Map<FlowBand, number>()
  const y1 = new Map<FlowBand, number>()
  const outgoing = new Map<string, FlowBand[]>()
  const incoming = new Map<string, FlowBand[]>()
  for (const band of model.bands) {
    if (!outgoing.has(band.from)) outgoing.set(band.from, [])
    if (!incoming.has(band.to)) incoming.set(band.to, [])
    outgoing.get(band.from)!.push(band)
    incoming.get(band.to)!.push(band)
  }
  const stack = (bands: FlowBand[], own: (band: FlowBand) => string, other: (band: FlowBand) => string) => {
    const kept = (band: FlowBand) => (own(band) === other(band) ? 0 : 1)
    return [...bands].sort((x, y) => kept(x) - kept(y) || rank.get(other(x))! - rank.get(other(y))!)
  }
  for (const id of model.rows) {
    let cursor = nodeTop.get(id)!
    for (const band of stack(outgoing.get(id) ?? [], (item) => item.from, (item) => item.to)) {
      y0.set(band, cursor)
      cursor += band.orders.length * unit
    }
    cursor = nodeTop.get(id)!
    for (const band of stack(incoming.get(id) ?? [], (item) => item.to, (item) => item.from)) {
      y1.set(band, cursor)
      cursor += band.orders.length * unit
    }
  }
  const ribbons = model.bands.map((band) => ({ band, y0: y0.get(band)!, y1: y1.get(band)!, width: band.orders.length * unit }))
  return { unit, height: Math.max(0, top - rowGap), nodes, ribbons }
}

export interface DiffLink extends FlowBand {
  beforeMin: number
  afterMin: number
  changed: boolean
}

export interface EngineerSelection {
  from: string | null
  to: string | null
}

export function diffLinks(model: FlowModel, showAll: boolean, selection: EngineerSelection): DiffLink[] {
  const grouped = new Map<string, DiffLink>()
  for (const order of model.orders) {
    if (!showAll && order.from === order.to) {
      continue
    }
    if (selection.from !== null && order.from !== selection.from) {
      continue
    }
    if (selection.to !== null && order.to !== selection.to) {
      continue
    }
    const key = `${order.from}>${order.to}`
    const link = grouped.get(key) ?? { from: order.from, to: order.to, orders: [], beforeMin: 0, afterMin: 0, changed: false }
    link.orders.push(order.id)
    link.beforeMin += order.before ? minutes(order.before.stop.finish) - minutes(order.before.stop.start) : 0
    link.afterMin += order.after ? minutes(order.after.stop.finish) - minutes(order.after.stop.start) : 0
    link.changed ||= order.changed
    grouped.set(key, link)
  }
  if (showAll) {
    for (const node of model.nodes) {
      if (node.before === 0 && node.after === 0 && (selection.from === null || selection.from === node.id) && (selection.to === null || selection.to === node.id)) {
        grouped.set(`${node.id}>${node.id}`, { from: node.id, to: node.id, orders: [], beforeMin: 0, afterMin: 0, changed: false })
      }
    }
  }
  const rank = (a: string, b: string) => a === b ? 0 : a === UNPLACED ? 1 : b === UNPLACED ? -1 : a.localeCompare(b)
  return [...grouped.values()].sort((a, b) => rank(a.from, b.from) || rank(a.to, b.to))
}
