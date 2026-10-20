import { SquareParking } from 'lucide-react'
import { TransportIcon } from '../components/TransportIcon'
import { useT } from '../i18n/I18nProvider'
import type { Transport } from '../types'
import { trailStyle } from './trailStyle'
import './trails.css'

const TRANSPORTS: Transport[] = ['foot', 'bike', 'car', 'public']

export function TrailLegend() {
  const t = useT()
  const estimated = trailStyle({ transport: 'car', travelled: false, estimated: true })

  return (
    <div className="trail-legend" role="group" aria-label={t('ui.map.trail.title')}>
      <span className="trail-legend-title">{t('ui.map.trail.title')}</span>
      <ul>
        {TRANSPORTS.map((transport) => {
          const style = trailStyle({ transport, travelled: false, estimated: false })
          return (
            <li key={transport} className={transport === 'public' ? 'trail-legend-wide' : undefined}>
              <span className="trail-legend-sample" aria-hidden="true">
                <TrailLine dashArray={style.dashArray} weight={style.weight} />
                <TransportIcon transport={transport} />
              </span>
              <span>{t(`ui.map.trail.${transport}`)}</span>
            </li>
          )
        })}
        <li className="trail-legend-wide">
          <span className="trail-legend-sample" aria-hidden="true">
            <SquareParking className="parking-glyph" aria-hidden="true" />
          </span>
          <span>{t('ui.map.trail.parking')}</span>
        </li>
        <li className="trail-legend-wide">
          <span className="trail-legend-sample" aria-hidden="true">
            <TrailLine dashArray={estimated.dashArray} weight={estimated.weight} />
          </span>
          <span>{t('ui.map.trail.estimated')}</span>
        </li>
        <li className="trail-legend-wide">
          <span className="trail-legend-sample" aria-hidden="true">
            <i className="trail-turn-dot" />
          </span>
          <span>{t('ui.map.trail.turn')}</span>
        </li>
      </ul>
    </div>
  )
}

function TrailLine({ dashArray, weight }: { dashArray: string | undefined; weight: number }) {
  return (
    <svg className="trail-legend-line" viewBox="0 0 34 10" aria-hidden="true">
      <line x1="1" y1="5" x2="33" y2="5" strokeWidth={weight} strokeDasharray={dashArray} />
    </svg>
  )
}
