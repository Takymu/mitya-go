import type { Translator } from '../i18n/i18n'
import type { TripAnswer } from './usePublicTrips'

export function groundTransitAttribution(trips: Record<string, TripAnswer>, t: Translator): string {
  const hasGroundRoute = Object.values(trips).some((answer) => answer.trips.some((legs) =>
    legs.some((leg) => leg.mode === 'bus' || leg.mode === 'tram')))
  if (!hasGroundRoute) {
    return ''
  }

  const escape = (value: string) => {
    const span = document.createElement('span')
    span.textContent = value
    return span.innerHTML
  }
  return ` | <a href="https://data.mos.ru/">${escape(t('ui.map.attribution.moscow'))}</a>, <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>; ${escape(t('ui.map.attribution.changed'))}`
}
