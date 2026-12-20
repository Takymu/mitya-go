import type { PairComparison } from '../derive'
import { formatKm, formatNumber } from '../i18n/format'
import type { Translator } from '../i18n/i18n'

function decidingVerdict(t: Translator, comparison: PairComparison) {
  const deciding = comparison.rows.find((row) => row.key === comparison.decidedBy)
  if (comparison.winner === null || deciding === undefined) {
    return null
  }

  const amount = Math.abs(deciding.delta)
  return {
    key: deciding.key,
    winner: t(`ui.analysis.verdict.side.${comparison.winner}`),
    loser: t(`ui.analysis.verdict.side.${comparison.winner === 'a' ? 'b' : 'a'}`),
    count: amount,
    km: formatKm(amount, 1),
    shortKm: formatKm(amount, amount % 1 === 0 ? 0 : 1),
    shortCount: formatNumber(amount, 0),
  }
}

export function verdictText(t: Translator, comparison: PairComparison): string {
  const verdict = decidingVerdict(t, comparison)
  return verdict === null
    ? t('ui.analysis.verdict.equal', { a: t('ui.analysis.verdict.side.a'), b: t('ui.analysis.verdict.side.b') })
    : t(`ui.analysis.verdict.${verdict.key}`, verdict)
}

export function shortVerdictText(t: Translator, comparison: PairComparison): string {
  const verdict = decidingVerdict(t, comparison)
  return verdict === null ? t('ui.analysis.verdict.short.equal') : t(`ui.analysis.verdict.short.${verdict.key}`, verdict)
}
