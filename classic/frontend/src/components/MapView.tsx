import { useEffect, useMemo } from 'react'
import {
  CircleMarker,
  MapContainer,
  Marker,
  Polyline,
  TileLayer,
  Tooltip,
  useMap,
} from 'react-leaflet'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

import { workerColor } from '../colors'
import type { Diff, Plan, Scenario } from '../types'
import type { DomainManifest } from '../domain'
import { jobSummary } from '../domain'

const officeIcon = L.divIcon({
  className: '',
  html:
    '<div style="width:18px;height:18px;border-radius:4px;background:#1d2430;' +
    'border:2px solid #fff;box-shadow:0 0 0 1px #1d2430"></div>',
  iconSize: [18, 18],
  iconAnchor: [9, 9],
})

/** Выездная база — тот же значок, но полый: старт не из офиса участка. */
const baseIcon = L.divIcon({
  className: '',
  html:
    '<div style="width:14px;height:14px;border-radius:3px;background:#fff;' +
    'border:3px solid #1d2430"></div>',
  iconSize: [14, 14],
  iconAnchor: [7, 7],
})

function FitBounds({ scenario }: { scenario: Scenario }) {
  const map = useMap()
  useEffect(() => {
    const points: [number, number][] = scenario.jobs
      .filter((o) => o.lat !== null && o.lon !== null)
      .map((o) => [o.lat as number, o.lon as number])
    if (scenario.base.lat !== null && scenario.base.lon !== null) {
      points.push([scenario.base.lat, scenario.base.lon])
    }
    if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30] })
  }, [scenario.id, map])
  return null
}

interface Props {
  manifest: DomainManifest | null
  scenario: Scenario
  plan: Plan
  diff: Diff | null
  /** Ломаные по дорогам; когда их нет, маршруты рисуются прямыми отрезками. */
  geometry: Record<string, [number, number][]> | null
  selectedOrder: string | null
  selectedEngineer: string | null
  onSelectOrder: (jobId: string | null) => void
}

export function MapView({
  manifest,
  scenario,
  plan,
  diff,
  geometry,
  selectedOrder,
  selectedEngineer,
  onSelectOrder,
}: Props) {
  const workerIds = useMemo(() => scenario.workers.map((e) => e.id), [scenario])
  const jobsById = useMemo(
    () => Object.fromEntries(scenario.jobs.map((o) => [o.id, o])),
    [scenario],
  )
  const assignment = useMemo(() => {
    const map: Record<string, { workerId: string; seq: number; start: string; locked: boolean }> =
      {}
    for (const route of plan.routes) {
      for (const stop of route.stops) {
        map[stop.job_id] = {
          workerId: route.worker_id,
          seq: stop.seq,
          start: stop.start,
          locked: stop.locked,
        }
      }
    }
    return map
  }, [plan])

  const changedOrders = useMemo(
    () => new Set(diff ? diff.changed.map((c) => c.job_id).concat(diff.added) : []),
    [diff],
  )

  const center: [number, number] = [
    scenario.base.lat ?? 55.75,
    scenario.base.lon ?? 37.62,
  ]

  const visible = (workerId: string) =>
    selectedEngineer === null || selectedEngineer === workerId

  return (
    <MapContainer center={center} zoom={11} className="leaflet-container" preferCanvas>
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <FitBounds scenario={scenario} />

      {plan.routes
        .filter((route) => route.stops.length && visible(route.worker_id))
        .map((route) => {
          const color = workerColor(workerIds, route.worker_id)
          // Если пришла геометрия по дорогам — рисуем её, иначе прямые отрезки
          // между точками. Вид линии одинаков, отличается только достоверность.
          const road = geometry?.[route.worker_id]
          const path: [number, number][] = road ? road : []
          if (!road) {
            // Маршрут начинается в стартовой точке исполнителя, а не обязательно
            // в офисе: у части исполнителей Юго-Востока это выездная база
            // в Домодедове или Кашире (ТЗ §2.4).
            const start =
              scenario.workers.find((e) => e.id === route.worker_id)?.start ?? scenario.base
            if (start.lat != null && start.lon != null) {
              path.push([start.lat, start.lon])
            }
            for (const stop of route.stops) {
              const job = jobsById[stop.job_id]
              if (job?.lat != null && job.lon != null) path.push([job.lat, job.lon])
            }
          }
          return (
            <Polyline
              key={route.worker_id}
              positions={path}
              pathOptions={{
                color,
                weight: selectedEngineer === route.worker_id ? 4 : 2.5,
                opacity: 0.75,
              }}
            />
          )
        })}

      {scenario.jobs
        .filter((job) => job.lat != null && job.lon != null)
        .map((job) => {
          const info = assignment[job.id]
          const assigned = Boolean(info)
          if (assigned && !visible(info.workerId)) return null
          const color = assigned ? workerColor(workerIds, info.workerId) : '#ffffff'
          const changed = changedOrders.has(job.id)
          return (
            <CircleMarker
              key={job.id}
              center={[job.lat as number, job.lon as number]}
              radius={selectedOrder === job.id ? 9 : job.priority === 'urgent' ? 7 : 5.5}
              pathOptions={{
                color: changed ? '#f0a500' : assigned ? '#ffffff' : '#c9513e',
                weight: changed ? 3 : selectedOrder === job.id ? 3 : 1.5,
                fillColor: color,
                fillOpacity: info?.locked ? 0.45 : 0.95,
                dashArray: job.geocode_quality === 'district' ? '3 3' : undefined,
              }}
              eventHandlers={{ click: () => onSelectOrder(job.id) }}
            >
              <Tooltip direction="top" offset={[0, -6]}>
                <div style={{ maxWidth: 260 }}>
                  <b>{job.id}</b>
                  {job.priority === 'urgent' && ' · срочная'}
                  <br />
                  {jobSummary(manifest, job)} · {job.service_min} мин
                  <br />
                  окно {job.window_start}–{job.window_end}
                  <br />
                  {job.address}
                  <br />
                  {assigned ? (
                    <>
                      <b>
                        {scenario.workers.find((e) => e.id === info.workerId)?.name}
                      </b>
                      , визит №{info.seq}, начало {info.start}
                    </>
                  ) : (
                    <b style={{ color: '#c9513e' }}>не назначена</b>
                  )}
                </div>
              </Tooltip>
            </CircleMarker>
          )
        })}

      {scenario.base.lat != null && scenario.base.lon != null && (
        <Marker position={[scenario.base.lat, scenario.base.lon]} icon={officeIcon}>
          <Tooltip direction="top" offset={[0, -10]}>
            Офис участка: {scenario.base.address}
          </Tooltip>
        </Marker>
      )}

      {/* Выездные базы: исполнители, начинающие день не в офисе участка. */}
      {Array.from(
        new Map(
          scenario.workers
            .filter(
              (e) =>
                e.start.lat != null &&
                e.start.lon != null &&
                (e.start.lat !== scenario.base.lat || e.start.lon !== scenario.base.lon),
            )
            .map((e) => [`${e.start.lat},${e.start.lon}`, e]),
        ).values(),
      ).map((worker) => (
        <Marker
          key={`base-${worker.id}`}
          position={[worker.start.lat as number, worker.start.lon as number]}
          icon={baseIcon}
        >
          <Tooltip direction="top" offset={[0, -10]}>
            {worker.start.address}
          </Tooltip>
        </Marker>
      ))}
    </MapContainer>
  )
}
