import { formatDuration } from './i18n/format'
import type { Stop } from './types'

export function minutes(value: string): number {
  const [h, m] = value.split(':').map(Number)
  return h * 60 + m
}

export function hhmm(value: number): string {
  const whole = Math.floor(value)
  const h = Math.floor(whole / 60)
  const m = whole % 60
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`
}

export const formatMinutes = formatDuration

export const departureMin = (stop: Stop) => (stop.departure ? minutes(stop.departure) : minutes(stop.arrival) - stop.travel_min)
