import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { useEffect, useRef } from 'react'
import { type Job, type Shift, type Location, initials, route } from './data'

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
function icon(className: string, title: string, size: number) {
  const element = document.createElement('span')
  element.textContent = title
  return L.divIcon({ className, html: element, iconSize: [size, size], iconAnchor: [size / 2, size / 2] })
}

export function CityMap({
  s,
  job,
  choose,
  preview,
}: {
  s: Shift
  job: Job
  choose: (id: string) => void
  preview: string
}) {
  const element = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map>()
  const layer = useRef<L.LayerGroup>()
  const wid = preview || job.owner || job.proposed || ''
  useEffect(() => {
    const m = L.map(element.current!, {
      zoomControl: false,
      zoomSnap: 0.25,
      minZoom: 9,
      maxZoom: 16,
      attributionControl: false,
    })
    map.current = m
    L.imageOverlay('/nsk.svg', bounds).addTo(m)
    L.control.attribution({ prefix: false }).addAttribution(attribution).addTo(m)
    L.control.zoom({ position: 'topright', zoomInTitle: 'Приблизить', zoomOutTitle: 'Отдалить' }).addTo(m)
    for (const [lat, lon, t] of labels) {
      L.marker([lat, lon], {
        icon: icon('district ' + (t === 'Новосибирск' ? 'city' : t === 'Обь' ? 'river' : ''), t, 1),
        interactive: false,
        zIndexOffset: -5000,
      }).addTo(m)
    }
    layer.current = L.layerGroup().addTo(m)
    const observer = new ResizeObserver(() => m.invalidateSize())
    observer.observe(element.current!)
    return () => {
      observer.disconnect()
      m.remove()
    }
  }, [])
  const extent = [...s.jobs, ...s.workers].map((p) => point(p).join(',')).join('|')
  useEffect(() => {
    map.current!.fitBounds(L.latLngBounds([...s.jobs, ...s.workers].map(point)), {
      padding: [48, 64],
      maxZoom: 13,
      animate: false,
    })
  }, [extent])
  useEffect(() => {
    const group = layer.current!.clearLayers()
    const worker = s.workers.find((w) => w.id === wid)
    const index = new Map(s.jobs.map((j) => [j.id, j]))
    for (const w of s.workers) {
      const seq = route(s, w.id).filter((k) => k !== job.id)
      if (w.id === wid || !seq.length) continue
      const path = [point(w), ...seq.map((k) => point(index.get(k)!))]
      L.polyline(path, {
        color: '#397f71',
        weight: 2.5,
        dashArray: '4 6',
        opacity: 0.67,
        interactive: false,
      }).addTo(group)
    }
    if (worker) {
      const ids = route(s, wid)
      const seq = ids.includes(job.id) ? ids : [job.id, ...ids]
      const path = [point(worker), ...seq.map((key) => point(s.jobs.find((j) => j.id === key)!))]
      L.polyline(path, { color: 'white', weight: 7, opacity: 0.9, interactive: false }).addTo(group)
      L.polyline(path, { color: '#04745a', weight: 4, interactive: false }).addTo(group)
      L.marker(point(worker), {
        title: worker.name,
        icon: icon('map-worker', initials(worker.name), 32),
        zIndexOffset: 900,
      }).addTo(group)
    }
    for (const j of s.jobs) {
      const active = job.id === j.id
      const color = active
        ? 'chosen'
        : j.urgent
          ? 'urgent'
          : j.status === 'done'
            ? 'done'
            : j.owner
              ? 'fixed'
              : ''
      const marker = L.marker(point(j), {
        icon: icon('job-pin ' + color, active ? '' : j.status === 'done' ? '✓' : '', active ? 31 : 18),
        title: j.title,
        zIndexOffset: active ? 1600 : 0,
      })
        .addTo(group)
        .on('click', () => choose(j.id))
      const str = document.createElement('b')
      str.textContent = j.title
      marker.bindTooltip(str, { direction: 'top', offset: [0, -15] })
    }
  }, [s, job, wid, choose])
  useEffect(() => {
    if (!map.current!.getBounds().pad(-0.08).contains(point(job))) map.current!.panTo(point(job))
  }, [job.id])
  return (
    <div className="map-wrap">
      <div ref={element} className="citymap" />
      <div className="map-label">
        № {job.id} · {job.address}
      </div>
      <div className="map-key">
        <i />
        Заявки <i className="k-worker" />
        Мастер <i className="k-path" />
        Схема выездов
      </div>
      {!bounds.contains(point(job)) && <div className="outside">Адрес вне офлайн-карты Новосибирска</div>}
    </div>
  )
}
