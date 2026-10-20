import { useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import { ArrowLeft, Bike, BusFront, Car, ExternalLink, Footprints, LocateFixed, MapPin, SquareParking } from 'lucide-react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from 'react-leaflet'

import { usePluginQuery } from '../../data/hooks'
import type { LatLon } from '../../geo'
import { addressWithoutCity } from '../../derive'
import { useT } from '../../i18n/I18nProvider'
import { formatDuration, formatKm } from '../../i18n/format'
import type { EngineerView, PathsView, PlanView } from '../../kernel/types'
import { useParking } from '../../map/useParking'
import { usePublicTrips } from '../../map/usePublicTrips'
import { groundTransitAttribution } from '../../map/groundTransitAttribution'
import type { DayRow } from './engineer-day'
import { navigationLeg, navigationStages, navigatorUrl, type NavigationSegment } from './navigation'
import './navigation.css'

const destinationIcon = L.divIcon({ className: 'ea-map-marker ea-map-destination', html: renderToStaticMarkup(<MapPin aria-hidden="true" />), iconSize: undefined })
const startIcon = L.divIcon({ className: 'ea-map-marker ea-map-origin', html: renderToStaticMarkup(<span />), iconSize: undefined })
const locationIcon = L.divIcon({ className: 'ea-map-marker ea-map-location', html: renderToStaticMarkup(<span />), iconSize: undefined })
const parkingIcon = L.divIcon({ className: 'ea-map-marker ea-map-parking', html: renderToStaticMarkup(<SquareParking aria-hidden="true" />), iconSize: undefined })

interface EngineerNavigationProps {
  view: PlanView
  engineer: EngineerView
  rows: DayRow[]
  current: number
  onBack: () => void
}

export function EngineerNavigation({ view, engineer, rows, current, onBack }: EngineerNavigationProps) {
  const t = useT()
  const back = useRef<HTMLButtonElement>(null)
  const paths = usePluginQuery<PathsView>('kernel.paths', { day_id: view.day.id, plan_id: view.plan!.id, engineer_ids: [engineer.id] })
  const parking = useParking(view.day.id, view.plan!.id)
  const transitRoutes = useMemo(() => {
    if (engineer.mode !== 'public' || paths.data?.plan?.id !== view.plan!.id || paths.data.plan.version !== view.plan!.version) {
      return {}
    }
    return { [engineer.id]: paths.data.legs[engineer.id] ?? [] }
  }, [engineer.id, engineer.mode, paths.data, view.plan])
  const trips = usePublicTrips(transitRoutes, view.day.id, view.plan!.id)
  const visit = parking.data?.visits.find((item) => item.engineer_id === engineer.id && item.order_id === rows[current].visit.order_id) ?? null
  const leg = navigationLeg(rows, current, engineer, paths.data, visit, trips[engineer.id], view.plan!)
  const location = useLocalPosition()
  const [following, setFollowing] = useState(true)

  useEffect(() => {
    back.current?.focus()
  }, [])

  if (leg === null) {
    return null
  }
  const points = leg.segments.flatMap((segment) => segment.path)
  const destination: LatLon = [leg.destination.lat, leg.destination.lon]
  const origin: LatLon | null = leg.origin ? [leg.origin.lat, leg.origin.lon] : null
  const frame = [...(origin ? [origin] : []), ...points, destination]

  return (
    <section className="ea-navigation" aria-label={t('ui.engineer-app.navigator')} onKeyDown={(event) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        onBack()
      }
    }}>
      <header className="ea-nav-header">
        <button className="ea-nav-back ea-quiet" type="button" ref={back} onClick={onBack}>
          <ArrowLeft aria-hidden="true" /><span>{t('ui.engineer-app.navigation.back')}</span>
        </button>
        <h1>{addressWithoutCity(leg.destination.address)}</h1>
        <dl className="ea-nav-facts">
          <div><dt>{t('ui.engineer-app.navigation.distance')}</dt><dd>{formatKm(leg.row.visit.travel_m / 1000)}</dd></div>
          <div><dt>{t('ui.engineer-app.arrive')}</dt><dd>{t('ui.engineer-app.time', { at: leg.row.visit.arrive })}</dd></div>
          <div><dt>{t('ui.engineer-app.road')}</dt><dd>{formatDuration(leg.row.visit.travel_min)}</dd></div>
        </dl>
      </header>
      <div className="ea-nav-map" role="region" aria-label={t('ui.engineer-app.navigation.map')}>
        <MapContainer center={origin ?? destination} zoom={15} zoomControl={false} className="ea-navigation-map">
          <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" attribution={`&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>${groundTransitAttribution(trips, t)}`} />
          <NavigationCamera points={frame} position={location.point} following={following} onDrag={() => setFollowing(false)} />
          {leg.segments.map((segment, index) => <Polyline key={index} positions={segment.path} className={`ea-nav-line ea-nav-line-${segment.mode}${segment.estimated ? ' ea-nav-line-estimated' : ''}`} interactive={false} />)}
          {origin && <Marker position={origin} icon={startIcon} title={t('ui.engineer-app.navigation.origin')} interactive={false} keyboard={false}><Tooltip>{leg.origin!.address}</Tooltip></Marker>}
          <Marker position={destination} icon={destinationIcon} title={leg.destination.address} interactive={false} keyboard={false}><Tooltip>{leg.destination.address}</Tooltip></Marker>
          {leg.parkingPoint && <Marker position={leg.parkingPoint} icon={parkingIcon} title={t('ui.engineer-app.navigation.parking')} interactive={false} keyboard={false}><Tooltip>{t('ui.engineer-app.navigation.parking')}</Tooltip></Marker>}
          {location.point && <Marker position={location.point} icon={locationIcon} title={t('ui.engineer-app.navigation.position')} interactive={false} keyboard={false} />}
        </MapContainer>
        <button className="ea-nav-follow ea-secondary" type="button" aria-pressed={following} disabled={location.point === null} onClick={() => setFollowing((value) => !value)} aria-label={t('ui.engineer-app.navigation.follow')} title={t('ui.engineer-app.navigation.follow')}><LocateFixed aria-hidden="true" /></button>
        {location.error && <p className="ea-nav-location-message" role="status">{t(location.error)}</p>}
      </div>
      <div className="ea-nav-directions" role="region" aria-label={t('ui.engineer-app.navigation.stages')} tabIndex={0}>
        {leg.segments.length === 0 ? <p role="status">{t(paths.state === 'loading' ? 'ui.engineer-app.loading' : 'ui.engineer-app.navigation.no-shape')}</p> : (
          <ol className="ea-nav-stage-list">
            {navigationStages(leg).map((stage, index) => <li key={index}><TravelIcon mode={stage.mode} /><span>{stage.text ? t(stage.mode === 'foot' ? 'ui.engineer-app.navigation.walk' : 'ui.engineer-app.navigation.ride', stage.text.params) : t(stage.mode === 'parking' ? 'ui.engineer-app.navigation.parking' : `ui.engineer-app.navigation.mode.${stage.mode}`)}</span><span className="ea-nav-stage-metrics">{stage.distanceM > 0 && <span>{stage.distanceM < 1000 ? t('ui.engineer-app.navigation.meters', { distance: Math.round(stage.distanceM) }) : formatKm(stage.distanceM / 1000)}</span>}{stage.duration !== null && <span>{formatDuration(stage.duration)}</span>}</span></li>)}
            <li><MapPin aria-hidden="true" /><span>{addressWithoutCity(leg.destination.address)}</span></li>
          </ol>
        )}
        <a className="ea-nav-external" href={navigatorUrl(leg.destination, engineer.mode, null)} target="_blank" rel="noreferrer"><span>{t('ui.engineer-app.navigation.external')}</span><ExternalLink aria-hidden="true" /></a>
      </div>
    </section>
  )
}

function TravelIcon({ mode }: Pick<NavigationSegment, 'mode'>) {
  const icons = { car: Car, foot: Footprints, bike: Bike, public: BusFront, parking: SquareParking }
  const Icon = icons[mode as keyof typeof icons] ?? MapPin

  return <Icon aria-hidden="true" />
}

function useLocalPosition() {
  const [point, setPoint] = useState<LatLon | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const geolocation = navigator.geolocation
    if (!geolocation?.watchPosition) {
      setError('ui.engineer-app.navigation.location-unavailable')
      return
    }
    let active = true
    const watch = geolocation.watchPosition((position) => {
      if (active) {
        setPoint([position.coords.latitude, position.coords.longitude])
        setError(null)
      }
    }, (failure) => {
      if (active) {
        setError(failure.code === 1 ? 'ui.engineer-app.navigation.location-denied' : 'ui.engineer-app.navigation.location-unavailable')
      }
    }, { enableHighAccuracy: true, maximumAge: 10000, timeout: 20000 })

    return () => {
      active = false
      geolocation.clearWatch(watch)
    }
  }, [])

  return { point, error }
}

function NavigationCamera({ points, position, following, onDrag }: { points: LatLon[]; position: LatLon | null; following: boolean; onDrag: () => void }) {
  const map = useMap()
  const frame = JSON.stringify(points)
  useMapEvents({ dragstart: onDrag })

  useEffect(() => {
    const padding = parseFloat(getComputedStyle(map.getContainer()).getPropertyValue('--space-7'))
    map.invalidateSize()
    map.fitBounds(L.latLngBounds(JSON.parse(frame) as LatLon[]), { padding: [padding, padding], maxZoom: 16, animate: false })
  }, [map, frame])

  useEffect(() => {
    if (following && position) {
      map.setView(position, map.getZoom(), { animate: false })
    }
  }, [map, position, following, frame])

  return null
}
