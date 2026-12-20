import { tr } from '../i18n/i18n'
import type { Metric, PathsView, PlanView, Unplaced } from '../kernel/types'
import { hhmm } from '../time'
import type { Engineer, Metrics, Order, Plan, PlanGeometry, Route, Scenario, Skill, Stop, Transport, Unassigned } from '../types'

export interface KernelDisplay {
  plan: Plan
  scenario: Scenario
  geometry: PlanGeometry
}

const SKILLS: Skill[] = ['local', 'connection', 'emergency']
const TRANSPORTS: Transport[] = ['car', 'foot', 'bike', 'public']
const METERS_PER_KM = 1000

export function kernelDisplay(view: PlanView, paths: PathsView | null): KernelDisplay | null {
  if (view.plan === null) {
    return null
  }
  const scenario = kernelScenario(view)
  const routeLegs = paths !== null && paths.plan !== null && paths.plan.id === view.plan.id && paths.plan.version === view.plan.version ? paths.legs : {}
  const plan = planOf(view, scenario, routeLegs)

  return { plan, scenario, geometry: { ...geometryOf(routeLegs), estimated: paths?.plan?.id === view.plan.id && paths.plan.version === view.plan.version ? paths.estimated : undefined } }
}

export function kernelScenario(view: PlanView): Scenario {
  return scenarioOf(view, view.orders.map(orderOf), view.engineers.map(engineerOf))
}

function scenarioOf(view: PlanView, orders: Order[], engineers: Engineer[]): Scenario {
  return {
    id: view.day.id,
    name: view.day.title,
    date: view.day.date,
    office: placeOf(view.day.fields.office) ?? { address: view.day.title, lat: null, lon: null },
    orders,
    engineers,
    events: [],
    meta: { source: 'kernel', generator_seed: null, geocoder: 'kernel', notes: '' },
  }
}

function planOf(view: PlanView, scenario: Scenario, routeLegs: Record<string, [number, number][][]>): Plan {
  const metrics = metricsOf(view, scenario)
  const timeLimit = numberAt(view.plan?.params.settings.kernel?.time_limit_s)

  return {
    id: view.plan!.id,
    version: view.plan!.version,
    scenario_id: scenario.id,
    kind: 'optimized',
    origin: originOf(view.plan!.origin),
    params: {
      objective: view.plan!.params.plugins.includes('rating') && view.plan!.params.settings.rating?.priority === true ? 'rating_priority' : 'auto',
      time_limit_s: timeLimit ?? 20,
      seed: view.plan!.seed ?? numberAt(view.plan!.params.settings.kernel?.seed) ?? 0,
      stability_weight_m: numberAt(view.plan!.params.settings.stability?.price_m) ?? 0,
      lunch: view.plan!.params.plugins.includes('lunch-break'),
      allow_reschedule: true,
      travel_model: 'kernel',
      plugins: view.plan!.params.plugins,
      variable_duration: view.plan!.params.plugins.includes('duration-variable'),
      start_mode: 'existing',
    },
    planned_from: `${view.day.date}T${hhmm(view.plan!.planned_from)}:00`,
    parent_plan_id: view.plan!.parent_id,
    event: null,
    routes: view.plan!.routes
      ? Object.entries(view.plan!.routes).map(([engineerId, orderIds]) => routeOf(engineerId, orderIds, view, scenario, routeLegs))
      : [],
    unassigned: view.unassigned.map(unassignedOf),
    metrics,
    explanations: {},
    route_explanations: {},
    plan_explanation: '',
  }
}

function routeOf(
  engineerId: string,
  orderIds: readonly string[],
  view: PlanView,
  scenario: Scenario,
  routeLegs: Record<string, [number, number][][]>,
): Route {
  const found = view.routes[engineerId]
  const legs = routeLegs[engineerId] ?? []
  const stops: Stop[] = orderIds.map((orderId, index) => {
    const visit = found?.visits[index]
    const order = scenario.orders.find((item) => item.id === orderId)
    const arrive = visit?.arrive ?? 0
    const start = visit?.start ?? arrive
    const finish = visit?.finish ?? start
    return {
      order_id: orderId,
      seq: index + 1,
      travel_km: (visit?.travel_m ?? 0) / METERS_PER_KM,
      travel_min: visit?.travel_min ?? 0,
      arrival: hhmm(arrive),
      wait_min: Math.max(0, start - arrive),
      start: hhmm(start),
      finish: hhmm(finish),
      locked: visit?.frozen ?? false,
      late_min: order !== undefined && start > orderWindowEnd(order) ? start - orderWindowEnd(order) : 0,
      departure: hhmm(visit?.depart ?? arrive),
      travel_path: legs[index],
    }
  })

  return {
    engineer_id: engineerId,
    stops,
    distance_km: (found?.distance_m ?? 0) / METERS_PER_KM,
    travel_min: found?.travel_min ?? 0,
    work_min: found?.work_min ?? 0,
    wait_min: found?.wait_min ?? 0,
    end_time: hhmm(found?.end ?? 0),
    break: found?.break_span ? { start: hhmm(found.break_span[0]), finish: hhmm(found.break_span[1]) } : null,
  }
}

function metricsOf(view: PlanView, scenario: Scenario): Metrics {
  const metric = (key: string) => valueOf(view.metrics, key)
  const routes = Object.values(view.routes)
  const placed = metric('kernel.placed') ?? 0
  const distanceKm = (metric('kernel.distance') ?? 0) / METERS_PER_KM
  const urgent = scenario.orders.filter((order) => order.priority === 'urgent').length
  const distanceByEngineer = Object.fromEntries(routes.map((route) => [route.engineer_id, route.distance_m / METERS_PER_KM]))

  return {
    orders_total: scenario.orders.length,
    assigned: placed,
    unassigned: view.unassigned.length,
    urgent_total: urgent,
    urgent_assigned: metric('coverage-tiers.emergency') ?? metric('coverage-tiers.emergencies') ?? 0,
    engineers_total: scenario.engineers.length,
    engineers_used: metric('kernel.engineers') ?? 0,
    distance_total_km: distanceKm,
    distance_per_order_km: placed > 0 ? distanceKm / placed : 0,
    distance_by_engineer: distanceByEngineer,
    travel_min_total: metric('kernel.time') ?? 0,
    work_min_total: routes.reduce((sum, route) => sum + route.work_min, 0),
    wait_min_total: routes.reduce((sum, route) => sum + route.wait_min, 0),
    utilization_by_engineer: null,
    extra_engineers_needed: 0,
    late_risk: null,
    rescheduled: null,
    response_measured: 0,
    response_median_min: 0,
    response_max_min: 0,
    response_over_norm: 0,
  }
}

function orderOf(view: PlanView['orders'][number]): Order {
  const fields = view.fields
  const windowStart = fields.window_start
  const windowEnd = fields.window_end
  const skill = SKILLS.find((known) => known === fields.skill) ?? 'local'
  const transport = TRANSPORTS.find((known) => known === fields.required_transport || known === fields.required_mode)

  return {
    id: view.id,
    external_id: textOf(fields.external_id),
    address: view.point?.address ?? textOf(fields.address),
    address_normalized: textOf(fields.address_normalized),
    district: textOf(fields.district),
    lat: view.point?.lat ?? null,
    lon: view.point?.lon ?? null,
    geocode_quality: textOf(fields.geocode_quality),
    skill,
    work_type: textOf(fields.work_type),
    description: textOf(fields.description),
    duration_min: view.service_min ?? numberAt(fields.duration_min) ?? 0,
    base_duration_min: numberAt(fields.duration_min) ?? undefined,
    window_start: typeof windowStart === 'string' ? windowStart : hhmm(numberAt(windowStart) ?? view.window?.start ?? 0),
    window_end: typeof windowEnd === 'string' ? windowEnd : hhmm(numberAt(windowEnd) ?? view.window?.end ?? 0),
    priority: fields.priority === 'urgent' ? 'urgent' : 'normal',
    priority_tier: numberAt(fields.priority_tier) ?? 3,
    required_transport: transport ?? null,
    attributes: { ...fields },
  }
}

function engineerOf(view: PlanView['engineers'][number]): Engineer {
  const fields = view.fields ?? {}
  const skills = Array.isArray(fields.skills) ? fields.skills.filter((item): item is Skill => SKILLS.some((known) => known === item)) : []
  const transport = TRANSPORTS.find((known) => known === view.mode) ?? 'car'
  const start = pointOf(view.start) ?? { address: textOf(fields.start), lat: null, lon: null }
  const home = pointOf(fields.home)

  return {
    id: view.id,
    name: view.name,
    skills,
    transport,
    shift_start: textOf(fields.shift_start) || hhmm(view.window?.start ?? 0),
    shift_end: textOf(fields.shift_end) || hhmm(view.window?.end ?? 0),
    start,
    home,
    start_mode: startModeOf(start, home),
    reserve: fields.reserve === true || typeof fields.rating_tier === 'string',
    rating_average: numberAt(fields.rating_average) ?? null,
    rating_count: numberAt(fields.rating_count) ?? 0,
    rating_score: numberAt(fields.rating_score) ?? undefined,
    rating_tier: typeof fields.rating_tier === 'string' ? fields.rating_tier : undefined,
    rating_source: typeof fields.rating_source === 'string' ? fields.rating_source : undefined,
  }
}

function unassignedOf(view: Unplaced): Unassigned {
  const detail = view.reason === null ? '' : tr(view.reason)
  return { order_id: view.order_id, reason_code: 'CAPACITY', reason: detail, detail }
}

function geometryOf(legs: Record<string, [number, number][][]>): PlanGeometry {
  const routes = Object.fromEntries(
    Object.entries(legs).flatMap(([engineerId, parts]) => {
      const joined = parts.flat()
      return joined.length > 0 ? [[engineerId, joined]] : []
    }),
  )
  return { available: true, source: 'kernel', profile: 'kernel', routes, legs, errors: [] }
}

function originOf(origin: string): Plan['origin'] {
  if (origin === 'manual') {
    return 'manual'
  }
  if (origin === 'event' || origin === 'drift') {
    return 'event'
  }
  return 'solver'
}

function orderWindowEnd(order: Order): number {
  const [hours, mins] = order.window_end.split(':').map(Number)
  return hours * 60 + mins
}

function startModeOf(start: { lat: number | null; lon: number | null }, home: { lat: number | null; lon: number | null } | null): Engineer['start_mode'] {
  if (start.lat !== null && start.lat === home?.lat && start.lon === home.lon) {
    return 'home'
  }
  return start.lat === null ? 'base' : 'office'
}

function placeOf(value: unknown): { address: string; lat: number | null; lon: number | null } | null {
  if (!isRecord(value)) {
    return null
  }
  return {
    address: textOf(value.address),
    lat: numberAt(value.lat),
    lon: numberAt(value.lon),
  }
}

function pointOf(value: unknown): { address: string; lat: number | null; lon: number | null } | null {
  if (!isRecord(value)) {
    return null
  }
  return { address: textOf(value.address), lat: numberAt(value.lat), lon: numberAt(value.lon) }
}

function valueOf(metrics: Metric[], key: string): number | null {
  return metrics.find((metric) => metric.key === key)?.value ?? null
}

function textOf(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function numberAt(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
