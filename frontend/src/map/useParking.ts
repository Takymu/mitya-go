import { useKernelPlan, usePluginQuery } from '../data/hooks'

export interface ParkingSpot {
  lat: number
  lon: number
}

export interface ParkingVisit {
  engineer_id: string
  order_id: string
  spot: ParkingSpot
  kind: string
  search_minutes: number
  walk_minutes: number
  walk_m: number
  arrive_at_s: number
  actual?: {
    spot: ParkingSpot
    tried: ParkingSpot[]
    search_minutes: number
    walk_minutes: number
  } | null
}

export interface ParkingView {
  visits: ParkingVisit[]
}

export function useParking(dayId: string | null, planId: string | null) {
  const plan = useKernelPlan(dayId, planId).data?.plan
  const result = usePluginQuery<ParkingView>('parking.plan', dayId === null || !plan ? null : { day_id: dayId, plan_id: planId, at: plan.planned_from })
  return { ...result, simulated: plan?.params.settings['field-sim']?.enabled === true }
}
