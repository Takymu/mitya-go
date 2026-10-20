import { currentLang, MinutesOfDayFormat } from './i18n'

const MINUTES_PER_HOUR = 60

export function formatNumber(value: number, digits = 0): string {
  return new Intl.NumberFormat(currentLang(), fractionDigits(digits)).format(value)
}

export function formatKm(value: number, digits = 1): string {
  return new Intl.NumberFormat(currentLang(), { style: 'unit', unit: 'kilometer', ...fractionDigits(digits) }).format(value)
}

export function formatPercent(share: number, digits = 0): string {
  return new Intl.NumberFormat(currentLang(), { style: 'percent', ...fractionDigits(digits) }).format(share)
}

export function formatDuration(minutes: number): string {
  const whole = Math.round(minutes)
  const hours = Math.floor(whole / MINUTES_PER_HOUR)
  const rest = whole % MINUTES_PER_HOUR

  const parts: string[] = []
  if (hours > 0) {
    parts.push(formatUnit(hours, 'hour'))
  }
  if (rest > 0 || hours === 0) {
    parts.push(formatUnit(rest, 'minute'))
  }

  return parts.join(' ')
}

export function formatTime(minutes: number): string {
  return new MinutesOfDayFormat(currentLang(), { hour: 'numeric', minute: 'numeric' }).format(minutes)
}

export function formatDate(isoDay: string): string {
  const dotted = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(isoDay)
  const time = Date.parse(dotted ? `${dotted[3]}-${dotted[2]}-${dotted[1]}` : isoDay)
  if (Number.isNaN(time)) {
    return isoDay
  }
  return new Intl.DateTimeFormat(currentLang(), { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(time)
}

function fractionDigits(digits: number): Intl.NumberFormatOptions {
  return { minimumFractionDigits: digits, maximumFractionDigits: digits }
}

function formatUnit(value: number, unit: 'hour' | 'minute'): string {
  return new Intl.NumberFormat(currentLang(), { style: 'unit', unit }).format(value)
}
