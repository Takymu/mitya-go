import { useT } from '../i18n/I18nProvider'
import { engineerName } from '../labels'
import { useEditor } from '../shell/editor-context'
import { hhmm } from '../time'
import { fieldRows, type FieldRow } from './real-day'
import { useRealDay } from './use-real-day'
import './day.css'

const NO_ENGINEERS: [] = []

export function FieldData() {
  const { scenario, selectEngineer } = useEditor()
  const t = useT()
  const real = useRealDay()
  const orders = scenario?.orders ?? NO_ENGINEERS
  const rows = real.day === null ? [] : fieldRows(real.day, real.field, (orderId) => orders.find((order) => order.id === orderId)?.address ?? orderId)

  if (!real.active) {
    return null
  }
  if (real.state === 'loading') {
    return <p className="fd-empty">{t('ui.day.field.loading')}</p>
  }
  if (real.state === 'error') {
    return <p className="fd-empty" role="alert">{t('ui.day.field.unavailable')}</p>
  }

  return (
    <div className="fd-panel">
      <table className="fd-table">
        <thead>
          <tr>
            <th scope="col">{t('ui.day.field.col.engineer')}</th>
            <th scope="col">{t('ui.day.field.col.status')}</th>
            <th scope="col">{t('ui.day.field.col.place')}</th>
            <th scope="col">{t('ui.day.field.col.mark')}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.engineerId}>
              <th scope="row">
                <button type="button" className="fd-name" onClick={() => selectEngineer(row.engineerId)}>
                  {engineerName(scenario?.engineers ?? NO_ENGINEERS, row.engineerId)}
                </button>
              </th>
              <td>
                <span className={`status s-${row.status}`}>{t(`ui.day.engineer.${row.status}`)}</span>
              </td>
              <td className="fd-place">{placeOf(row, t('ui.day.field.unknown'))}</td>
              <td className="fd-mark">{markOf(row, t)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <p className="fd-empty">{t('ui.day.field.empty')}</p>}
    </div>
  )
}

function placeOf(row: FieldRow, unknown: string): string {
  if (row.position === null) {
    return unknown
  }
  return row.address || `${row.position[0].toFixed(5)}, ${row.position[1].toFixed(5)}`
}

function markOf(row: FieldRow, t: ReturnType<typeof useT>): string {
  if (row.lastSeenS === null) {
    return t('ui.day.field.no-mark')
  }
  const time = t('ui.day.field.mark', { time: hhmm(Math.floor(row.lastSeenS / 60)) })
  return row.mark.stale ? `${time} · ${t('ui.day.field.offline', { minutes: row.mark.minutes ?? 0 })}` : time
}
