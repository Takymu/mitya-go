import { useEffect } from 'react'
import { useMap } from 'react-leaflet'

import type { LatLon } from '../geo'
import { tr } from '../i18n/i18n'
import { useT } from '../i18n/I18nProvider'
import { TRANSPORT_RU } from '../labels'
import { goToPoint } from '../map-focus'
import type { Engineer } from '../types'
import { PLACE_GLYPH } from './mapIcons'
import { PinIcon } from './OrderCard'
import './PlaceCard.css'

export const PLACE_TITLE = {
  get office() {
    return tr('ui.map.place.office')
  },
  get base() {
    return tr('ui.map.place.base')
  },
  get home() {
    return tr('ui.map.place.home')
  },
}

interface PlaceMarkProps {
  kind: keyof typeof PLACE_GLYPH
}

export function PlaceMark({ kind }: PlaceMarkProps) {
  return <span className={`place-mark inline ${kind}`} dangerouslySetInnerHTML={{ __html: PLACE_GLYPH[kind] }} />
}

export interface PlaceFocusTarget {
  point: LatLon
  nonce: number
}

interface PlaceFocusProps {
  focus: PlaceFocusTarget | null
}

export function PlaceFocus({ focus }: PlaceFocusProps) {
  const map = useMap()
  useEffect(() => {
    if (focus) {
      goToPoint(map, focus.point)
    }
  }, [focus?.nonce])
  return null
}

interface PlaceCardProps {
  title: string
  address: string
  point: LatLon
  engineers: Engineer[]
  colorOf: (engineerId: string) => string
  onSelectEngineer?: (engineerId: string | null) => void
}

interface EngineerLineProps {
  engineer: Engineer
  color: string
  onOpen: () => void
}

function EngineerLine({ engineer, color, onOpen }: EngineerLineProps) {
  const t = useT()

  return (
    <li className="oc-engineer">
      <span className="oc-swatch" style={{ background: color }} />
      <div>
        <button type="button" className="oc-link" onClick={onOpen}>
          {engineer.name}
        </button>
        <div className="oc-sub">
          {t('ui.map.place.shift', { transport: TRANSPORT_RU[engineer.transport], start: engineer.shift_start, end: engineer.shift_end })}
        </div>
      </div>
    </li>
  )
}

export function PlaceCard({ title, address, point, engineers, colorOf, onSelectEngineer }: PlaceCardProps) {
  const map = useMap()
  const t = useT()
  const open = (engineerId: string) => {
    map.closePopup()
    onSelectEngineer?.(engineerId)
  }
  return (
    <div className="oc">
      <div className="oc-head">
        <span className="oc-id">{title}</span>
      </div>
      <div className="oc-address">
        <PinIcon />
        <button type="button" className="oc-link" onClick={() => goToPoint(map, point)}>
          {address}
        </button>
      </div>
      <div className="pc-crew">
        <div className="oc-sub">
          {t('ui.map.place.crew', { count: engineers.length })}
        </div>
        <ul className="pc-list">
          {engineers.map((engineer) => (
            <EngineerLine key={engineer.id} engineer={engineer} color={colorOf(engineer.id)} onOpen={() => open(engineer.id)} />
          ))}
        </ul>
      </div>
    </div>
  )
}
