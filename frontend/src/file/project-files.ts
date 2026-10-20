import { tr } from '../i18n/i18n'
import type { Plan, SavedPlan, Scenario } from '../types'

const RECENT_KEY = 'recent-projects'
const RECENT_LIMIT = 5
const REVOKE_DELAY_MS = 1000
const BOM = '﻿'
const FORMULA_START = /^[=+\-@\t\r]/
const CSV_COLUMNS = ['engineer', 'visit', 'order', 'address', 'window', 'arrival', 'start', 'finish', 'km']

export function readRecent(key = RECENT_KEY): string[] {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(key) ?? '[]')
    return Array.isArray(stored) ? stored.filter((id): id is string => typeof id === 'string') : []
  } catch {
    return []
  }
}

export function pushRecent(id: string, key = RECENT_KEY): void {
  const next = [id, ...readRecent(key).filter((item) => item !== id)].slice(0, RECENT_LIMIT)
  try {
    localStorage.setItem(key, JSON.stringify(next))
  } catch {
    return
  }
}

export function routesCsv(plan: Plan, scenario: Scenario): string {
  const names = new Map(scenario.engineers.map((engineer) => [engineer.id, engineer.name]))
  const orders = new Map(scenario.orders.map((order) => [order.id, order]))
  const head = CSV_COLUMNS.map((column) => tr(`ui.file.csv.${column}`))

  const rows = plan.routes.flatMap((route) =>
    route.stops.map((stop, index) => {
      const order = orders.get(stop.order_id)
      const slot = order ? `${order.window_start}-${order.window_end}` : ''
      return [names.get(route.engineer_id) ?? route.engineer_id, index + 1, stop.order_id, order?.address ?? '', slot, stop.arrival, stop.start, stop.finish, decimal(stop.travel_km)]
    }),
  )

  return BOM + [head, ...rows].map((row) => row.map(cell).join(';')).join('\r\n')
}

export function downloadText(fileName: string, text: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = fileName
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), REVOKE_DELAY_MS)
}

export function newestSavedId(items: SavedPlan[], name: string): string | null {
  const named = items.filter((item) => item.name === name).sort((a, b) => b.saved_at.localeCompare(a.saved_at))
  return named[0]?.id ?? null
}

function cell(value: string | number): string {
  const text = typeof value === 'string' && FORMULA_START.test(value) ? `'${value}` : String(value)
  if (!/[;"\r\n]/.test(text)) {
    return text
  }

  return `"${text.replace(/"/g, '""')}"`
}

function decimal(value: number): string {
  return value.toFixed(1).replace('.', ',')
}
