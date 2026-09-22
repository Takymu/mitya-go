/** Типы отражают модели бэкенда (backend/planner/core/models.py). */

export type Skill = 'local' | 'connection' | 'emergency'
export type Transport = 'car' | 'foot' | 'bike' | 'public'
export type Priority = 'normal' | 'urgent'
export type Objective = 'auto' | 'min_workers' | 'min_distance'

export interface Point {
  address: string
  lat: number | null
  lon: number | null
}

export interface Job {
  id: string
  external_id: string
  address: string
  address_normalized: string
  district: string
  lat: number | null
  lon: number | null
  geocode_quality: string
  skill: Skill
  work_type: string
  description: string
  service_min: number
  window_start: string
  window_end: string
  priority: Priority
  required_transport: Transport | null
  attributes: Record<string, unknown>
}

export interface Worker {
  id: string
  name: string
  skills: Skill[]
  mode: Transport
  available_from: string
  available_to: string
  start: Point
}

export interface Stop {
  job_id: string
  seq: number
  travel_km: number
  travel_min: number
  arrival: string
  wait_min: number
  start: string
  finish: string
  locked: boolean
  /** На сколько минут визит начат позже обещанного клиенту окна. */
  late_min: number
}

export interface Route {
  worker_id: string
  stops: Stop[]
  distance_km: number
  travel_min: number
  work_min: number
  wait_min: number
  end_time: string
}

export interface Unassigned {
  job_id: string
  reason_code: string
  reason: string
  /** Подробности: какое ограничение отсекло всех, какого ресурса не хватило. */
  params: Record<string, unknown>
  /** Коротко — для значка; формулирует предметная область. */
  title: string
}

export interface Metrics {
  jobs_total: number
  assigned: number
  unassigned: number
  urgent_total: number
  urgent_assigned: number
  workers_total: number
  workers_used: number
  distance_total_km: number
  distance_per_job_km: number
  distance_by_worker: Record<string, number>
  travel_min_total: number
  work_min_total: number
  wait_min_total: number
  utilization_by_worker: Record<string, number>
  extra_workers_needed: number
  late_risk: number
  /** Сколько визитов перенесено за пределы обещанного окна. */
  rescheduled: number
}

export interface Check {
  ok: boolean
  text: string
}

export interface JobExplanation {
  job_id: string
  worker_id: string
  headline: string
  checks: Check[]
  travel: string
  alternatives: string[]
  why: string
}

export type PlanEvent =
  | { type: 'job_added'; time: string; job: Partial<Job> & { id: string } }
  | { type: 'job_cancelled'; time: string; job_id: string }
  | { type: 'worker_unavailable'; time: string; worker_id: string }

export interface Plan {
  id: string
  scenario_id: string
  kind: 'optimized' | 'baseline'
  params: { objective: Objective; time_limit_s: number; [k: string]: unknown }
  planned_from: string
  parent_plan_id: string | null
  event: PlanEvent | null
  routes: Route[]
  unassigned: Unassigned[]
  metrics: Metrics
  explanations: Record<string, JobExplanation>
  route_explanations: Record<string, string>
  plan_explanation: string
}

export interface Scenario {
  id: string
  name: string
  date: string
  base: Point
  jobs: Job[]
  workers: Worker[]
  events: PlanEvent[]
  meta: { source: string; generator_seed: number | null; geocoder: string; notes: string }
}

export interface ScenarioBrief {
  id: string
  /** Предметная область сценария. */
  domain: string
  name: string
  date: string
  jobs: number
  workers: number
  /** Наименьшее число исполнителей; null — область не умеет менять состав. */
  workers_min: number | null
  events: number
  base: string
}

export interface MetricRow {
  key: string
  title: string
  ours: number
  baseline: number
  delta: number
  better: boolean | null
}

export interface ControlRow {
  title: string
  ours: number
  control: number
}

/** Справочное сопоставление с фактическим ручным распределением из выгрузки. */
export interface ControlReference {
  available: boolean
  summary: string
  brigades: number
  covered_jobs: number
  late_starts: number
  rows: ControlRow[]
}

export interface PlanResponse {
  optimized: Plan
  baseline: Plan
  comparison: MetricRow[]
  control: ControlReference
  scenario: Scenario
}

export interface Change {
  job_id: string
  from_worker: string | null
  to_worker: string | null
  from_seq: number | null
  to_seq: number | null
  from_start: string | null
  to_start: string | null
}

export interface Diff {
  event: PlanEvent
  before_plan_id: string
  after_plan_id: string
  changed: Change[]
  newly_assigned: string[]
  newly_unassigned: string[]
  removed: string[]
  added: string[]
  routes_changed: string[]
  locked_stops: number
  metrics_before: Metrics
  metrics_after: Metrics
  summary: string
}

/** Ломаные маршрутов по дорогам. Только для отрисовки, на расчёт не влияют. */
export interface PlanGeometry {
  available: boolean
  source: string
  profile: string
  routes: Record<string, [number, number][]>
  errors: string[]
}

export interface ReplanResponse {
  plan: Plan
  diff: Diff
  scenario: Scenario
}

export const SKILL_RU: Record<Skill, string> = {
  local: 'Локальные работы',
  connection: 'Подключение и дозаказы',
  emergency: 'Аварийные работы',
}

export const TRANSPORT_RU: Record<Transport, string> = {
  car: 'автомобиль',
  foot: 'пешком',
  bike: 'велосипед',
  public: 'общественный транспорт',
}

export const SKILL_COLOR: Record<Skill, string> = {
  local: '#4c9f70',
  connection: '#3f76c4',
  emergency: '#c9513e',
}
