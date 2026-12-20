import { useEngineerColor } from '../colors'
import { useT } from '../i18n/I18nProvider'
import { candidateDeltaKm, engineerName, signed } from '../labels'
import type { Candidate, Plan, Scenario } from '../types'

const WIDTH = 180
const HEIGHT = 72
const PAD = 12

interface DragPreviewProps {
  scenario: Scenario
  plan: Plan
  orderId: string
  engineerId: string
  row: Candidate | null
}

type Point = [number, number]

export function DragPreview({ scenario, plan, orderId, engineerId, row }: DragPreviewProps) {
  const t = useT()
  const color = useEngineerColor()(engineerId)
  const engineer = scenario.engineers.find((item) => item.id === engineerId)
  const route = plan.routes.find((item) => item.engineer_id === engineerId)
  const current = route?.stops.map((stop) => stop.order_id) ?? []
  const next = row?.preview_routes[engineerId] ?? current
  const points = pointsOf(scenario)
  const start = pointOf(engineer?.start ?? scenario.office)
  const currentPoints = pathOf(current, points, start)
  const nextPoints = pathOf(next, points, start)
  const orderPoint = points.get(orderId) ?? null
  const projection = projector([...currentPoints, ...nextPoints, ...(orderPoint ? [orderPoint] : [])])

  return (
    <div className="drag-preview" role="status" aria-live="polite">
      {projection && (
        <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden>
          {currentPoints.length > 1 && <polyline className="current" points={currentPoints.map(projection).map(pair).join(' ')} />}
          {nextPoints.length > 1 && <polyline className="next" points={nextPoints.map(projection).map(pair).join(' ')} stroke={color} />}
          {orderPoint && <circle className="inserted" cx={projection(orderPoint)[0]} cy={projection(orderPoint)[1]} r="4" stroke={color} />}
        </svg>
      )}
      <div className="drag-preview-text">
        <b>{engineer ? engineerName(scenario.engineers, engineerId) : engineerId}</b>
        {row === null ? (
          <span>{t('ui.planning.drag.checking')}</span>
        ) : row.feasible ? (
          <span>
            {t('ui.planning.drag.summary', { arrival: row.arrival ?? '', km: signed(candidateDeltaKm(row)) })}
            {row.added_min != null && ` · ${t('ui.planning.drag.added', { minutes: signed(row.added_min, 0) })}`}
          </span>
        ) : (
          <span className="bad">{t('ui.planning.drag.refused', { reason: row.reason ?? t('ui.planning.cands.unfit') })}</span>
        )}
      </div>
    </div>
  )
}

function pointsOf(scenario: Scenario): Map<string, Point> {
  const points = new Map<string, Point>()
  for (const order of scenario.orders) {
    const point = pointOf(order)
    if (point) {
      points.set(order.id, point)
    }
  }
  return points
}

function pointOf(point: { lat: number | null; lon: number | null } | null | undefined): Point | null {
  return point && point.lat !== null && point.lon !== null ? [point.lat, point.lon] : null
}

function pathOf(ids: string[], points: Map<string, Point>, start: Point | null): Point[] {
  const path: Point[] = start ? [start] : []
  for (const id of ids) {
    const point = points.get(id)
    if (point) {
      path.push(point)
    }
  }
  return path
}

function projector(points: Point[]): ((point: Point) => Point) | null {
  if (points.length < 2) {
    return null
  }
  const lats = points.map(([lat]) => lat)
  const lons = points.map(([, lon]) => lon)
  const minLat = Math.min(...lats)
  const maxLat = Math.max(...lats)
  const minLon = Math.min(...lons)
  const maxLon = Math.max(...lons)
  const spanLat = maxLat - minLat || 1
  const spanLon = maxLon - minLon || 1

  return ([lat, lon]) => [
    PAD + ((lon - minLon) / spanLon) * (WIDTH - 2 * PAD),
    HEIGHT - PAD - ((lat - minLat) / spanLat) * (HEIGHT - 2 * PAD),
  ]
}

function pair([x, y]: Point): string {
  return `${x.toFixed(1)},${y.toFixed(1)}`
}
