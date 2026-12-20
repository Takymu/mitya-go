import { useCallback, useEffect, useState } from 'react'
import { Satellite, X } from 'lucide-react'

import { useT } from '../i18n/I18nProvider'
import { command, query } from '../kernel/client'

export const FIELD_SIM = 'field-sim'
export const DRIVEN_QUERY = `${FIELD_SIM}.driven`
const REFRESH_MS = 15_000

export function GpsImitation({ dayId }: { dayId: string }) {
  const t = useT()
  const [driven, setDriven] = useState<string[] | null>(null)
  const [enabled, setEnabled] = useState(false)
  const [pending, setPending] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const load = useCallback(() => Promise.all([
    query<string[]>(DRIVEN_QUERY, { day_id: dayId }),
    query<boolean>(`${FIELD_SIM}.enabled`, { day_id: dayId }),
  ]).then(([nextDriven, nextEnabled]) => {
    setDriven(nextDriven)
    setEnabled(nextEnabled)
  }, () => setDriven(null)), [dayId])

  useEffect(() => {
    void load()
    const timer = window.setInterval(() => void load(), REFRESH_MS)
    return () => window.clearInterval(timer)
  }, [load])

  const toggle = async (name: 'connect' | 'disconnect') => {
    setPending(true)
    setFailed(null)
    try {
      await command({ name: `${FIELD_SIM}.${name}`, day_id: dayId })
      await load()
    } catch (error) {
      setFailed(error instanceof Error ? error.message : String(error))
    } finally {
      setPending(false)
    }
  }

  if (driven === null) {
    return null
  }
  return (
    <>
      {!enabled ? (
        <button type="button" className="ghost small dy-gps" disabled={pending} onClick={() => void toggle('connect')}>
          <Satellite className="dy-gps-icon" aria-hidden />
          {t('ui.day.gps.connect')}
        </button>
      ) : (
        <span className="dy-gps dy-gps-on">
          <Satellite className="dy-gps-icon" aria-hidden />
          {t('ui.day.gps.state', { count: driven.length })}
          <button type="button" className="ghost small dy-gps-off" disabled={pending} aria-label={t('ui.day.gps.disconnect')} title={t('ui.day.gps.disconnect')} onClick={() => void toggle('disconnect')}>
            <X className="dy-gps-icon" aria-hidden />
          </button>
        </span>
      )}
      {failed !== null && <span className="dy-gps-failed" role="alert">{t('ui.day.gps.failed', { reason: failed })}</span>}
    </>
  )
}
