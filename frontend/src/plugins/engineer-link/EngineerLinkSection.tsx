import { useMemo, useRef, useState } from 'react'

import { useT } from '../../i18n/I18nProvider'
import { command, KernelError } from '../../kernel/client'
import type { Message } from '../../kernel/types'
import type { SlotProps } from '../../slots/types'
import { hhmm } from '../../time'
import { usePresence, type Presence } from './presence'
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
  const item = presence instanceof Error ? null : presence?.find((entry) => entry.engineer_id === engineerId) ?? null

  return (
    <section className="el-section" aria-label={t('ui.day.link.title')}>
      <h3 className="el-title">{t('ui.day.link.title')}</h3>
      {item && <PresenceBadge item={item} />}
      <IssuedLink key={JSON.stringify([dayId, engineerId])} dayId={dayId} engineerId={engineerId} />
    </section>
  )
}

function IssuedLink({ dayId, engineerId }: { dayId: string; engineerId: string }) {
  const t = useT()
  const [url, setUrl] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const issuing = useRef(false)
  const [error, setError] = useState<Message | null>(null)

  async function issue() {
    if (issuing.current) {
      return
    }
    issuing.current = true
    setPending(true)
    setError(null)
    try {
      const committed = await command({ name: 'engineer-link.issue', day_id: dayId, args: { engineer_id: engineerId } })
      if (typeof committed.result.url !== 'string' || !committed.result.url) {
        throw new Error()
      }
      setUrl(committed.result.url)
    } catch (failure) {
      setError(failure instanceof KernelError && failure.reasons[0] ? failure.reasons[0] : { key: 'ui.day.link.failed', params: {} })
    } finally {
      issuing.current = false
      setPending(false)
    }
  }

  return (
    <div className="el-issue" aria-live="polite" aria-busy={pending}>
      {url ? (
        <div className="el-body">
          <QrCode text={url} label={t('ui.day.link.qr')} />
          <a className="el-url" href={url} target="_blank" rel="noreferrer">
            {t('ui.day.link.open')}
          </a>
        </div>
      ) : (
        <button type="button" className="small" disabled={pending} onClick={issue}>
          {t(pending ? 'ui.day.link.issuing' : 'ui.day.link.issue')}
        </button>
      )}
      {error && <p className="el-error" role="alert">{t(error) === error.key ? t('ui.day.link.failed') : t(error)}</p>}
    </div>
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
