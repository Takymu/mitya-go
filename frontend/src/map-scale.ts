import { currentLang } from './i18n/i18n'

const METERS_PER_KM = 1000

export function niceMeters(meters: number): number {
  const power = 10 ** Math.floor(Math.log10(meters))
  const lead = meters / power
  return power * (lead >= 5 ? 5 : lead >= 2 ? 2 : 1)
}

export function scaleLabel(meters: number): string {
  const unit = meters >= METERS_PER_KM ? 'kilometer' : 'meter'
  const value = meters >= METERS_PER_KM ? meters / METERS_PER_KM : meters

  return new Intl.NumberFormat(currentLang(), { style: 'unit', unit }).format(value)
}

export function scaleBar(metersAcross: number, maxPx: number): { px: number; label: string } {
  if (!(metersAcross > 0)) {
    return { px: 0, label: '' }
  }
  const meters = niceMeters(metersAcross)

  return { px: Math.round((maxPx * meters) / metersAcross), label: scaleLabel(meters) }
}
