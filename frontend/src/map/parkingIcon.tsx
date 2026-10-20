import L from 'leaflet'
import { SquareParking } from 'lucide-react'
import { renderToStaticMarkup } from 'react-dom/server'

export const parkingIcon = L.divIcon({
  className: 'parking-icon-wrap',
  html: renderToStaticMarkup(<span className="parking-marker"><SquareParking className="parking-glyph" aria-hidden="true" /></span>),
  iconSize: undefined,
  iconAnchor: undefined,
})

export const parkingTriedIcon = L.divIcon({ ...parkingIcon.options, className: 'parking-icon-wrap parking-tried' })

export const parkingDoorIcon = L.divIcon({ ...parkingIcon.options, className: 'parking-icon-wrap parking-at-door' })
