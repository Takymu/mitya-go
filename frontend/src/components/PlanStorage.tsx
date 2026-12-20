import { useEffect, useState } from 'react'

import { currentLang, tr } from '../i18n/i18n'
import { formatNumber } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import type { SavedPlan } from '../types'
import './PlanStorage.css'

interface SavedPlanListProps {
  onList: () => Promise<SavedPlan[]>
  onLoad: (item: SavedPlan) => Promise<void>
  onDelete: (id: string) => Promise<void>
  onOpened: (item: SavedPlan) => void
}

let lastOpened: SavedPlan | null = null

export function takeOpenedPlan(): SavedPlan | null {
  const item = lastOpened
  lastOpened = null
  return item
}

export function defaultName(): string {
  return tr('ui.file.default-name', { stamp: stamp(new Date()) })
}

export function SavedPlanList({ onList, onLoad, onDelete, onOpened }: SavedPlanListProps) {
  const t = useT()
  const [items, setItems] = useState<SavedPlan[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [doomed, setDoomed] = useState<string | null>(null)

  const refresh = () => onList().then(setItems).catch(() => setItems([]))

  useEffect(() => {
    void refresh()
  }, [])

  const open = async (item: SavedPlan) => {
    setBusy(true)
    lastOpened = item
    try {
      await onLoad(item)
      onOpened(item)
    } catch {
      lastOpened = null
      return
    } finally {
      setBusy(false)
    }
  }

  const remove = async (id: string) => {
    setBusy(true)
    try {
      await onDelete(id)
      setDoomed(null)
      await refresh()
    } finally {
      setBusy(false)
    }
  }

  if (items === null) {
    return (
      <div className="ps-empty">
        <span className="spinner" aria-hidden />
      </div>
    )
  }
  if (items.length === 0) {
    return <div className="ps-empty muted">{t('ui.file.saved.none')}</div>
  }

  return (
    <>
      {items.map((item) =>
        doomed === item.id ? (
          <div key={item.id} className="ps-row doomed">
            <span className="ps-ask">{t('ui.file.saved.ask', { name: item.name })}</span>
            <button type="button" className="danger small" disabled={busy} onClick={() => void remove(item.id)}>
              {t('ui.file.saved.delete')}
            </button>
            <button type="button" className="ghost small" autoFocus onClick={() => setDoomed(null)}>
              {t('ui.common.cancel')}
            </button>
          </div>
        ) : (
          <div key={item.id} className="ps-row">
            <button type="button" className="ps-open" disabled={busy} onClick={() => void open(item)}>
              <b>{item.name}</b>
              <span className="muted">
                {t('ui.file.saved.meta', {
                  saved: stamp(new Date(item.saved_at)),
                  assigned: item.metrics.assigned,
                  total: item.metrics.orders_total,
                  engineers: item.metrics.engineers_used,
                  km: formatNumber(item.metrics.distance_total_km),
                })}
              </span>
            </button>
            <button
              type="button"
              className="icon ps-delete"
              aria-label={t('ui.file.saved.delete-named', { name: item.name })}
              title={t('ui.file.saved.delete')}
              onClick={() => setDoomed(item.id)}
            >
              <svg viewBox="0 0 16 16" className="glyph" aria-hidden>
                <path d="M3.5 4.5h9M6.5 4.5V3h3v1.5M5 4.5l.5 8h5l.5-8" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          </div>
        ),
      )}
    </>
  )
}

function stamp(date: Date): string {
  return date.toLocaleString(currentLang(), { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}
