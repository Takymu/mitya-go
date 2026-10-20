import { useEffect, useMemo, useRef, useState } from 'react'
import { Check, Copy, ExternalLink, Smartphone } from 'lucide-react'

import { useObjectAction } from '../../shell/ObjectCommands'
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
  const [revision, setRevision] = useState(0)
  const engineerId = selection.engineers[0]
  if (dayId === null || !engineerId) {
    return null
  }
  return (
    <section className="el-section" aria-label={t('ui.day.link.title')}>
      <h3 className="el-title">{t('ui.day.link.title')}</h3>
      <PresenceStatus key={JSON.stringify([dayId, engineerId, revision])} dayId={dayId} at={at} engineerId={engineerId} />
      <IssuedLink key={JSON.stringify([dayId, engineerId])} dayId={dayId} engineerId={engineerId} onChanged={() => setRevision((current) => current + 1)} />
    </section>
  )
}

function PresenceStatus({ dayId, at, engineerId }: { dayId: string; at: number | null; engineerId: string }) {
  const t = useT()
  const presence = usePresence(dayId, at)
  const item = presence instanceof Error ? null : presence?.find((entry) => entry.engineer_id === engineerId) ?? null

  return (
    <div className="el-status-line">
      <span className={`el-status ${item?.linked ? item.online ? 'on' : 'off' : 'none'}`}>
        {t(item?.linked ? item.message : 'ui.day.link.unlinked')}
      </span>
      {item?.linked && item.last_seen_s !== null && <span className="el-seen">{t('ui.day.link.seen', { time: hhmm(Math.floor(item.last_seen_s / SECONDS_PER_MINUTE)) })}</span>}
    </div>
  )
}

function IssuedLink({ dayId, engineerId, onChanged }: { dayId: string; engineerId: string; onChanged: () => void }) {
  const { request, consume } = useObjectAction('engineer', engineerId)
  const t = useT()
  const [url, setUrl] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const issuing = useRef(false)
  const [error, setError] = useState<Message | null>(null)
  const [copied, setCopied] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const revokeButton = useRef<HTMLButtonElement>(null)
  const cancelButton = useRef<HTMLButtonElement>(null)
  const issueButton = useRef<HTMLButtonElement>(null)
  const focusIssue = useRef(false)

  useEffect(() => {
    if (url === null && focusIssue.current) {
      issueButton.current?.focus()
      focusIssue.current = false
    }
  }, [url])

  useEffect(() => {
    if (confirming) {
      dialog.current?.showModal()
      cancelButton.current?.focus()
    }
  }, [confirming])

  function closeConfirmation() {
    dialog.current?.close()
    setConfirming(false)
    revokeButton.current?.focus()
  }

  async function revoke() {
    if (issuing.current) {
      return
    }
    issuing.current = true
    setPending(true)
    setError(null)
    try {
      await command({ name: 'engineer-link.revoke', day_id: dayId, args: { engineer_id: engineerId } })
      focusIssue.current = true
      setUrl(null)
      setCopied(false)
      onChanged()
    } catch (failure) {
      setError(failure instanceof KernelError && failure.reasons[0] ? failure.reasons[0] : { key: 'ui.day.link.revoke.failed', params: {} })
    } finally {
      issuing.current = false
      setPending(false)
      closeConfirmation()
    }
  }

  async function issue() {
    if (issuing.current) {
      return
    }
    issuing.current = true
    setPending(true)
    setError(null)
    try {
      const committed = await command({ name: 'engineer-link.issue', day_id: dayId, args: { engineer_id: engineerId, page_origin: window.location.origin } })
      if (typeof committed.result.url !== 'string' || !committed.result.url) {
        throw new Error()
      }
      setUrl(committed.result.url)
      setCopied(false)
      onChanged()
    } catch (failure) {
      setError(failure instanceof KernelError && failure.reasons[0] ? failure.reasons[0] : { key: 'ui.day.link.failed', params: {} })
    } finally {
      issuing.current = false
      setPending(false)
    }
  }

  useEffect(() => {
    if (request?.action === 'link' && consume()) {
      void issue()
    }
  }, [request])

  async function copyLink() {
    if (!url) {
      return
    }
    setError(null)
    try {
      await navigator.clipboard.writeText(url)
      setCopied(true)
    } catch {
      setError({ key: 'ui.day.link.copy.failed', params: {} })
    }
  }

  return (
    <div className="el-issue" aria-live="polite" aria-busy={pending}>
      {url ? (
        <div className="el-body">
          <div className="el-link-field">
            <input className="el-url" readOnly value={url} aria-label={t('ui.day.link.url')} onFocus={(event) => event.currentTarget.select()} />
            <button type="button" className="el-copy small" aria-label={t(copied ? 'ui.day.link.copied' : 'ui.day.link.copy')} title={t(copied ? 'ui.day.link.copied' : 'ui.day.link.copy')} onClick={() => void copyLink()}>
              {copied ? <Check className="el-icon" aria-hidden /> : <Copy className="el-icon" aria-hidden />}
            </button>
          </div>
          <QrCode text={url} label={t('ui.day.link.qr')} />
          <div className="el-actions">
            <a className="button small" href={url} target="_blank" rel="noreferrer">
              <ExternalLink className="el-icon" aria-hidden />
              {t('ui.day.link.open')}
            </a>
            <button ref={revokeButton} type="button" className="el-revoke small" disabled={pending} onClick={() => setConfirming(true)}>
              {t('ui.day.link.revoke')}
            </button>
          </div>
        </div>
      ) : (
        <button ref={issueButton} type="button" className="primary small" disabled={pending} onClick={issue}>
          <Smartphone className="el-icon" aria-hidden />
          {t(pending ? 'ui.day.link.issuing' : 'ui.day.link.issue')}
        </button>
      )}
      {confirming && (
        <dialog ref={dialog} className="el-confirm" aria-label={t('ui.day.link.revoke.confirm')} onKeyDown={(event) => { if (event.key === 'Escape') { event.stopPropagation() } }} onCancel={(event) => { event.preventDefault(); if (!pending) { closeConfirmation() } }}>
          <p>{t('ui.day.link.revoke.confirm')}</p>
          <div className="el-confirm-actions">
            <button ref={cancelButton} type="button" disabled={pending} onClick={closeConfirmation}>{t('ui.common.cancel')}</button>
            <button type="button" className="danger" disabled={pending} onClick={() => void revoke()}>{t(pending ? 'ui.day.link.revoking' : 'ui.day.link.revoke')}</button>
          </div>
        </dialog>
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
