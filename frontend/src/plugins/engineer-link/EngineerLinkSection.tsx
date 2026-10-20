import { useMemo } from 'react'

import { useT } from '../../i18n/I18nProvider'
import type { SlotProps } from '../../slots/types'
import { hhmm } from '../../time'
import { engineerAppUrl, usePresence, type Presence } from './presence'
import { qrMatrix } from './qr'
import './engineer-link.css'

const QUIET_ZONE = 4
const SECONDS_PER_MINUTE = 60

export function EngineerLinkSection({ selection, dayId, at }: SlotProps) {
  const t = useT()
  const presence = usePresence(dayId, at)
  const engineerId = selection.engineers[0]
  if (dayId === null || !engineerId) {
    return null
  }
  const url = engineerAppUrl(engineerId)
  const item = presence instanceof Error ? null : presence?.find((entry) => entry.engineer_id === engineerId) ?? null

  return (
    <section className="el-section" aria-label={t('ui.day.link.title')}>
      <h3 className="el-title">{t('ui.day.link.title')}</h3>
      {item && <PresenceBadge item={item} />}
      <div className="el-body">
        <QrCode text={url} label={t('ui.day.link.qr')} />
        <a className="el-url" href={url} target="_blank" rel="noreferrer">
          {t('ui.day.link.open')}
        </a>
      </div>
    </section>
  )
}

export function PresenceBadge({ item }: { item: Presence }) {
  const t = useT()
  const tone = item.online ? 'on' : item.linked ? 'off' : 'none'

  return (
    <span className={`el-presence ${tone}`}>
      <i aria-hidden />
      {t(item.message)}
      {item.last_seen_s !== null && <span className="el-seen">{t('ui.day.link.seen', { time: hhmm(Math.floor(item.last_seen_s / SECONDS_PER_MINUTE)) })}</span>}
    </span>
  )
}

function QrCode({ text, label }: { text: string; label: string }) {
  const { path, size } = useMemo(() => qrPath(text), [text])

  return (
    <svg className="el-qr" viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label} shapeRendering="crispEdges">
      <rect className="el-qr-ground" width={size} height={size} />
      <path className="el-qr-dark" d={path} />
    </svg>
  )
}

function qrPath(text: string): { path: string; size: number } {
  const matrix = qrMatrix(text)
  const parts: string[] = []
  matrix.forEach((row, y) => {
    row.forEach((dark, x) => {
      if (dark) {
        parts.push(`M${x + QUIET_ZONE} ${y + QUIET_ZONE}h1v1h-1z`)
      }
    })
  })

  return { path: parts.join(''), size: matrix.length + QUIET_ZONE * 2 }
}
