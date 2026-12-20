import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { useEffect, useRef, useState } from 'react'
import { MapPinned, Route, Navigation } from 'lucide-react'
import {
  type Job,
  type Shift,
  type Location,
  type Geometry,
  type RoadLeg,
  initials,
  modes,
  read,
} from './data'

const point = (p: Location): L.LatLngTuple => [p.lat, p.lon]
const corner = (x: number, y: number) => L.CRS.EPSG3857.pointToLatLng(L.point(x * 256, y * 256), 12)
const bounds = L.latLngBounds(corner(2989, 1293), corner(2994, 1297))
const attribution =
  '<a href="https://openfreemap.org/">OpenFreeMap</a> © OpenMapTiles © <a href="https://osm.org/copyright">OpenStreetMap</a>'
const labels: [number, number, string][] = [
  [55.02, 82.906, 'Новосибирск'],
  [54.981, 82.862, 'ЛЕНИНСКИЙ'],
  [55.055, 82.976, 'ДЗЕРЖИНСКИЙ'],
  [55.068, 82.916, 'ЗАЕЛЬЦОВСКИЙ'],
  [55.006, 82.976, 'ОКТЯБРЬСКИЙ'],
  [55.041, 82.891, 'ВОКЗАЛ'],
  [55.001, 82.918, 'Обь'],
  [54.977, 82.937, 'Бугринский мост'],
]
const views = [
  ['all', 'Все', MapPinned],
  ['worker', 'Маршрут', Route],
  ['leg', 'К заявке', Navigation],
] as const
const palette = ['#427fb3', '#9775b5', '#407e9d', '#9160b0', '#5275ab', '#5e91a4']
function icon(className: string, title: string, size: number) {
  const element = document.createElement('span')
  element.textContent = title
  return L.divIcon({ className, html: element, iconSize: [size, size], iconAnchor: [size / 2, size / 2] })
}
function distance(metres: number) {
  return metres < 1000
    ? metres + ' м'
    : (metres / 1000).toLocaleString('ru-RU', { maximumFractionDigits: 1 }) + ' км'
}

// Arrowheads follow the shape, not the chord between the two addresses.
function arrows(m: L.Map, layer: L.LayerGroup, legs: RoadLeg[]) {
  layer.clearLayers()
  for (const leg of legs) {
    if (!leg.points?.length) continue
    const px = leg.points.map((p) => m.latLngToLayerPoint(p))
    let previous = px[0],
      walked = 0,
      next = 43
    for (const current of px.slice(1)) {
      const length = previous.distanceTo(current)
      while (walked + length >= next && length > 0) {
        const pos = previous.add(current.subtract(previous).multiplyBy((next - walked) / length))
        const angle = Math.atan2(current.y - previous.y, current.x - previous.x)
        const node = document.createElement('i')
        node.style.transform = 'rotate(' + angle + 'rad)'
        L.marker(m.layerPointToLatLng(pos), {
          interactive: false,
          keyboard: false,
          zIndexOffset: -1500,
          icon: L.divIcon({ className: 'road-arrow', html: node, iconSize: [12, 12] }),
        }).addTo(layer)
        next += 100
      }
      walked += length
      previous = current
    }
  }
}

export function CityMap({
  s,
  job,
  choose,
  preview,
  initialFocus = 'all',
}: {
  s: Shift
  job: Job
  choose: (id: string) => void
  preview: string
  initialFocus?: 'all' | 'worker' | 'leg'
}) {
  const element = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map>()
  const [focus, setFocus] = useState<'all' | 'worker' | 'leg'>(initialFocus)
  const wid = preview || job.owner || job.proposed || ''
  const worker = s.workers.find((w) => w.id === wid)
  const key =
    preview && preview !== job.proposed && job.status === 'open'
      ? new URLSearchParams({ job: job.id, worker: preview, revision: String(s.revision) }).toString()
      : ''
  const [changed, setChanged] = useState<{ key: string; geometry?: Geometry }>()
  useEffect(() => {
    if (!key) return
    const c = new AbortController()
    read<{ geometry: Geometry }>('/preview?' + key, { signal: c.signal })
      .then((result) => setChanged({ key, geometry: result.geometry }))
      .catch(() => {
        if (!c.signal.aborted) setChanged({ key })
      })
    return () => c.abort()
  }, [key])
  const geometry = key ? (changed?.key === key ? changed.geometry : undefined) : s.geometry
  const legs = geometry?.[wid] ?? []
  const leg = legs.find((l) => l.job === job.id)
  const active = focus === 'leg' && leg ? [leg] : legs
  const shown = focus === 'all' || !worker || (geometry && !leg?.points?.length) ? 'all' : focus
  const missing = (shown === 'all' ? Object.values(geometry ?? {}).flat() : active).filter(
    (l) => l.points === null,
  )
  const source = active.some((l) => l.source === 'local') ? 'Улицы OSM' : 'OSRM'
  const viewKey = JSON.stringify([shown, wid, job.id, legs.map((l) => l.job), Boolean(geometry), s.revision])
  useEffect(() => {
    const m = L.map(element.current!, {
      zoomControl: false,
      zoomSnap: 0.25,
      minZoom: 9,
      maxZoom: 17,
      attributionControl: false,
    })
    map.current = m
    L.imageOverlay('/nsk.svg', bounds, { pane: 'tilePane', zIndex: 0 }).addTo(m)
    L.tileLayer('/api/dispatch/streets/{x}/{y}.svg', {
      minZoom: 13,
      minNativeZoom: 14,
      maxNativeZoom: 14,
      maxZoom: 17,
      bounds,
      noWrap: true,
      zIndex: 3,
      keepBuffer: 1,
    }).addTo(m)
    L.control.attribution({ prefix: false }).addAttribution(attribution).addTo(m)
    L.control.zoom({ position: 'topright', zoomInTitle: 'Приблизить', zoomOutTitle: 'Отдалить' }).addTo(m)
    const districts = L.layerGroup().addTo(m)
    for (const [lat, lon, t] of labels) {
      L.marker([lat, lon], {
        icon: icon('district ' + (t === 'Новосибирск' ? 'city' : t === 'Обь' ? 'river' : ''), t, 1),
        interactive: false,
        keyboard: false,
        zIndexOffset: -5000,
      }).addTo(districts)
    }
    const switchLabels = () => {
      if (m.getZoom() > 13.5) districts.remove()
      else districts.addTo(m)
    }
    m.on('zoomend', switchLabels)
    const observer = new ResizeObserver(() => m.invalidateSize())
    observer.observe(element.current!)
    return () => {
      observer.disconnect()
      m.remove()
    }
  }, [])
  useEffect(() => {
    const m = map.current!
    const all = [...s.jobs, ...s.workers].map(point)
    const path = active.flatMap((l) => l.points ?? [])
    const fit =
      shown === 'all'
        ? all.concat(
            Object.values(geometry ?? {})
              .flat()
              .flatMap((l) => l.points ?? []),
          )
        : [...path, point(job)]
    if (shown === 'worker' && worker) fit.push(point(worker))
    if (shown !== 'all' && !geometry) return
    const compact = m.getSize().y < 345
    m.fitBounds(L.latLngBounds(fit), {
      paddingTopLeft: compact ? [75, 28] : [40, 72],
      paddingBottomRight: compact ? [60, 32] : [50, 65],
      maxZoom: shown === 'all' ? 13 : 16.5,
      animate: false,
    })
  }, [viewKey])
  useEffect(() => {
    const m = map.current!
    const group = L.layerGroup().addTo(m)
    const index = new Map(s.jobs.map((j) => [j.id, j]))
    const destinations = new Map<string, L.LatLngTuple>()
    const paths: { l: RoadLeg; selected: boolean; color: string }[] = []
    for (const [i, w] of s.workers.entries()) {
      if (w.id !== wid && shown !== 'all') continue
      const seq = geometry?.[w.id] ?? []
      for (const l of seq) {
        if (!l.points || l.points.length < 2 || (shown === 'leg' && l.job !== job.id)) continue
        destinations.set(l.job, l.points[l.points.length - 1])
        paths.push({
          l,
          selected: w.id === wid,
          color: w.id === wid ? '#007b5c' : palette[i % palette.length],
        })
      }
      if (w.id !== wid && seq.length) {
        L.marker(seq[0].points?.[0] ?? point(w), {
          icon: icon('start-pin', '', 11),
          title: w.name,
          zIndexOffset: -1000,
        }).addTo(group)
      }
    }
    paths.sort((a, b) => Number(a.selected) - Number(b.selected))
    for (const { l, selected, color } of paths) {
      const positions = l.points!
      const weight = selected ? 6 : 3.5
      L.polyline(positions, {
        color: '#fff',
        weight: weight + 3,
        opacity: 0.94,
        smoothFactor: 0,
        interactive: false,
      }).addTo(group)
      const road = L.polyline(positions, {
        color,
        weight,
        opacity: selected ? 1 : 0.86,
        smoothFactor: 0,
        className: selected ? 'road current-road' : 'road',
      })
        .addTo(group)
        .on('click', () => choose(l.job))
      const label = document.createElement('b')
      label.textContent = '№ ' + l.job + ' · ' + distance(l.metres) + ' · ≈ ' + l.minutes + ' мин'
      road.bindTooltip(label, { sticky: true })
    }
    const arrowGroup = L.layerGroup().addTo(group)
    const drawArrows = () => arrows(m, arrowGroup, active)
    drawArrows()
    m.on('zoomend', drawArrows)
    if (worker && leg) {
      const prev = legs[legs.indexOf(leg) - 1]
      const origin = shown === 'leg' && prev ? index.get(prev.job)! : worker
      L.marker(active[0]?.points?.[0] ?? point(origin), {
        title: worker.name + ' · ' + origin.address,
        icon: icon('map-worker', initials(worker.name), 32),
        zIndexOffset: 900,
      }).addTo(group)
    }
    for (const j of s.jobs) {
      const current = j.id === job.id
      const visit = legs.findIndex((l) => l.job === j.id)
      if (!current && (shown === 'leg' || (shown === 'worker' && visit < 0))) continue
      const style = current
        ? 'chosen'
        : visit >= 0
          ? 'in-route'
          : j.urgent
            ? 'urgent'
            : j.status === 'done'
              ? 'done'
              : j.owner
                ? 'fixed'
                : ''
      const number = visit >= 0 ? String(visit + 1) : j.status === 'done' ? '✓' : ''
      const marker = L.marker(destinations.get(j.id) ?? point(j), {
        icon: icon('job-pin ' + style, number, current ? 30 : visit >= 0 ? 23 : 16),
        title: j.title,
        zIndexOffset: current ? 1600 : 100,
      })
        .addTo(group)
        .on('click', () => choose(j.id))
      const str = document.createElement('b')
      str.textContent = '№ ' + j.id + ' · ' + j.address
      marker.bindTooltip(str, { direction: 'top', offset: [0, -15] })
    }
    return () => {
      m.off('zoomend', drawArrows)
      group.remove()
    }
  }, [s, job.id, geometry, shown, wid, choose])

  return (
    <>
      <div className="spread map-title">
        <h2>Карта выездов</h2>
        <div className="map-views">
          {views.map(([key, title, Icon]) => (
            <button
              key={key}
              type="button"
              disabled={key !== 'all' && !leg?.points?.length}
              aria-pressed={shown === key}
              onClick={() => setFocus(key)}
            >
              <Icon />
              {title}
            </button>
          ))}
        </div>
      </div>
      <div className="map-wrap">
        <div ref={element} className="citymap" />
        <div className="map-label">
          {worker && leg ? (
            <>
              <b>{worker.name}</b> · {modes[worker.mode]}
              <small>
                {shown === 'leg' ? 'К заявке № ' + job.id : 'Весь маршрут'} ·{' '}
                {distance(active.reduce((sum, l) => sum + l.metres, 0))} · ≈{' '}
                {active.reduce((sum, l) => sum + l.minutes, 0)} мин
              </small>
            </>
          ) : (
            '№ ' + job.id + ' · ' + job.address
          )}
        </div>
        <div className="map-key">
          {worker && leg ? (
            <>
              <i className="k-path" />
              {active.some((l) => l.points === null) ? 'Часть пути не построена' : source}
              <i className="k-active" />№ {job.id} · {job.address}
            </>
          ) : (
            <>
              <i />
              Заявки · Новосибирск
            </>
          )}
        </div>
        {!bounds.contains(point(job)) ? (
          <div className="outside">Адрес вне офлайн-карты Новосибирска</div>
        ) : !geometry ? (
          <div className="outside">
            {changed?.key === key ? 'Не удалось построить предпросмотр' : 'Строим маршрут…'}
          </div>
        ) : (
          missing.length > 0 && (
            <div className="outside">
              Нет пути к{' '}
              {missing
                .slice(0, 3)
                .map((l) => '№ ' + l.job)
                .join(', ')}
              . Время оценочное.
            </div>
          )
        )}
      </div>
    </>
  )
}
