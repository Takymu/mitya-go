export type Location = { lat: number; lon: number; address: string }
type Slot = Location & { id: string; start: string; end: string }
export type Worker = Slot & {
  mode: 'car' | 'bike' | 'foot'
  name: string
  district: string
  skills: string[]
  permits: Record<string, string>
  limit: number
  absent: boolean
}
export type Job = Slot & {
  title: string
  skill: string
  permit: string
  duration: number
  urgent: boolean
  note: string
  owner: string
  proposed: string | null
  reason: string
  status: 'open' | 'assigned' | 'accepted' | 'done' | 'deferred'
  minutes: number | null
  risk: boolean
  overdue: boolean
  reminder: boolean
  delivery: string
}
export type Option = {
  worker: string
  km: number
  minutes: number
  arrival: string
  finish: string
  home: boolean
}
export type Choices = { revision: number; choices: Option[]; reason: string; refused: Record<string, string> }
export type VisitSlot = {
  job: string
  depart: number
  start: number
  finish: number
  minutes: number
  metres: number
  late: boolean
}
export type DailySchedule = Record<
  string,
  {
    slots: VisitSlot[]
    free: [number, number][]
    closed: string[]
    travel: number
    work: number
  }
>
export type TransferPreview = { schedule: DailySchedule; geometry: Geometry; revision: number }
export const modes = { car: 'Авто', bike: 'Велосипед', foot: 'Пешком' }
export type RoadLeg = {
  job: string
  points: [number, number][] | null
  metres: number
  minutes: number
  source: 'osrm' | 'server' | 'local' | 'estimate' | 'same'
}
export type Geometry = Record<string, RoadLeg[]>
export type Shift = {
  day: string
  demo: boolean
  revision: number
  jobs: Job[]
  workers: Worker[]
  now: number
  home_rule: boolean
  routes: Record<string, string[]>
  geometry: Geometry
  schedule: DailySchedule
  undo: string | null
  invalid: boolean
  log: {
    at: number
    action: string
    job: string
    worker: string
    text: string
    reason: string
    source: string
  }[]
  report: {
    travel: number
    historical: number | null
    road_share: number
    work: number
    late: number
    assignments: number
    unchanged: number
    finished: number
    elapsed: number
  }
}
export type Send = (action: string, payload?: Record<string, unknown>, message?: string) => Promise<boolean>

export const api = '/api/dispatch'
export async function read<T>(path = '', init?: RequestInit): Promise<T> {
  const response = await fetch(api + path, init)
  const data = await response.json()
  if (!response.ok)
    throw Error(typeof data.detail === 'string' ? data.detail : 'Проверьте поля и формат времени')
  return data
}
export const clock = (n: number) =>
  [Math.floor(n / 60), n % 60].map((k) => String(k).padStart(2, '0')).join(':')
export const date = (d: string) =>
  new Date(d + 'T12:00:00').toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' })
export const name = (s: Shift, id: string) => s.workers.find((w) => w.id === id)?.name ?? id
export const initials = (n: string) =>
  n
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p.charAt(0))
    .join('')
export const status = (j: Job) =>
  ({
    open: j.proposed ? 'Предложена' : 'В очереди',
    assigned: 'Назначена',
    accepted: 'Принята',
    done: 'Выполнена',
    deferred: 'Перенесена',
  })[j.status]
export const shortTime = (v: number) =>
  v >= 60 ? Math.floor(v / 60) + ' ч ' + (v % 60 ? (v % 60) + ' мин' : '') : v + ' мин'
export const route = (s: Shift, w: string) => s.routes[w] || []
export const duration = (seconds: number) =>
  seconds < 60 ? seconds + ' с' : Math.floor(seconds / 60) + ' мин ' + (seconds % 60) + ' с'
export function sorted(s: Shift) {
  return [...s.jobs].sort((a, b) => Number(b.urgent) - Number(a.urgent) || a.end.localeCompare(b.end))
}
