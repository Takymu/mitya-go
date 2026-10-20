import { useEffect, useState } from 'react'
import { CircleMarker, Polygon } from 'react-leaflet'
import { useEngineerColor } from '../../colors'
import { usePlanView } from '../../data/hooks'
import { useT } from '../../i18n/I18nProvider'
import { query } from '../../kernel/client'
import type { SlotProps } from '../../slots/types'
import { useActiveTool } from '../../tools/registry'
import { ZONE_QUERY, ZONE_TOOL, zoneFeed, type Zone, type ZoneArgs } from './reachability'
import '../../map/time-cursor.css'

const FILL_OPACITY = 0.14
const EDGE_OPACITY = 0.7
const RING_RADIUS = 13

export default function ReachabilityLayer({ dayId, planId, at, selection }: SlotProps) {
  const tool = useActiveTool()
  const active = dayId !== null && planId !== null && tool?.id === ZONE_TOOL
  const engineerId = useZoneEngineer(active, selection.engineers[0] ?? null, selection.orders.length > 0)
  const zone = useZone(engineerId === null ? null : { day_id: dayId, plan_id: planId, at, engineer_id: engineerId })
  if (zone === null || zone.engineer_id !== engineerId) {
    return null
  }

  return <ZoneShape zone={zone} planId={planId} />
}

function ZoneShape({ zone, planId }: { zone: Zone; planId: string | null }) {
  const t = useT()
  const color = useEngineerColor()(zone.engineer_id)
  const { data } = usePlanView(planId)
  const points = new Map((data?.orders ?? []).map((order) => [order.id, order.point]))
  const edge = { color, weight: 2, opacity: EDGE_OPACITY }

  return (
    <>
      {zone.polygon.length > 2 && <Polygon positions={zone.polygon} pathOptions={{ ...edge, fillColor: color, fillOpacity: FILL_OPACITY }} interactive={false} />}
      {zone.orders.map(({ order_id }) => {
        const point = points.get(order_id)
        return point && <CircleMarker key={order_id} center={[point.lat, point.lon]} radius={RING_RADIUS} pathOptions={{ ...edge, weight: 3, fill: false }} interactive={false} />
      })}
      <div className="tc-zone" role="status">
        {zone.reason ? t(zone.reason) : <><b>{zone.title ? t(zone.title) : t('ui.time.zone')}</b> · {t('ui.time.zone.orders', { count: zone.orders.length })}</>}
      </div>
    </>
  )
}

function useZoneEngineer(active: boolean, selected: string | null, readingOrder: boolean): string | null {
  const [kept, setKept] = useState<string | null>(null)
  const next = active ? selected ?? (readingOrder ? kept : null) : null
  if (next !== kept) {
    setKept(next)
  }

  return next
}

function useZone(args: ZoneArgs | null): Zone | null {
  const [zone, setZone] = useState<Zone | null>(null)
  const [feed] = useState(() => zoneFeed((wanted) => query(ZONE_QUERY, { ...wanted }), setZone))
  const key = args === null ? null : JSON.stringify(args)

  useEffect(() => () => feed.stop(), [feed])
  useEffect(() => feed.want(args), [feed, key])

  return zone
}
