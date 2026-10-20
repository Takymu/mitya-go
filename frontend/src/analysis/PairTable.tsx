import { cx } from '../classes'
import type { PairComparison, PairRow } from '../derive'
import { formatKm, formatNumber } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'

interface PairTableProps {
  comparison: PairComparison
  titleA: string
  titleB: string
}

export function PairTable({ comparison, titleA, titleB }: PairTableProps) {
  const t = useT()

  return (
    <section className="an-card">
      <table className="table an-pair">
        <thead>
          <tr>
            <th>{t('ui.analysis.pair.metric')}</th>
            <th className="num">{titleA}</th>
            <th className="num">{titleB}</th>
            <th className="num">{t('ui.analysis.pair.delta')}</th>
          </tr>
        </thead>
        <tbody>
          {comparison.rows.map((row) => (
            <tr key={row.key}>
              <td>{t(`ui.analysis.pair.${row.key}`)}</td>
              <td className="num mono strong">{shown(row, row.a)}</td>
              <td className="num mono">{shown(row, row.b)}</td>
              <td className={cx('num mono delta', row.better === true && 'good', row.better === false && 'bad')}>{signedValue(row)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function shown(row: PairRow, value: number): string {
  return row.key === 'km' ? formatKm(value, 1) : formatNumber(value)
}

function signedValue(row: PairRow): string {
  if (row.delta === 0) {
    return formatNumber(0)
  }
  const sign = row.delta > 0 ? '+' : '−'

  return sign + shown(row, Math.abs(row.delta))
}
