import { useEffect, useMemo, useState } from 'react'

import { api } from './api'
import { kernelDisplay } from './data/kernel-display'
import { useLastCompute } from './data/last-compute'
import type { PlanView } from './kernel/types'
import type { Plan } from './types'

const keepMetricsOnly = () => undefined

export function useVariantPreviews(currentPlanId: string | null, kernelView: PlanView | null = null) {
  const [hoverVariant, setHoverVariant] = useState<string | null>(null)
  const [variantPlans, setVariantPlans] = useState<Record<string, Plan>>({})
  const compute = useLastCompute()
  const operationPreview = compute?.state === 'running' && compute.dayId === kernelView?.day.id
    ? compute.variants?.previews.find((preview) => preview.plan.id === hoverVariant) ?? null
    : null
  const operationDisplay = useMemo(() => operationPreview !== null && kernelView !== null
    ? kernelDisplay({
      ...kernelView,
      plan: operationPreview.plan,
      routes: operationPreview.routes,
      metrics: operationPreview.metrics,
      unassigned: operationPreview.unassigned,
      orders: operationPreview.orders,
      engineers: operationPreview.engineers,
    }, null)
    : null, [operationPreview, kernelView])

  useEffect(() => {
    if (!hoverVariant || variantPlans[hoverVariant] || kernelView !== null) {
      return
    }
    api
      .getPlan(hoverVariant)
      .then((response) => setVariantPlans((cache) => ({ ...cache, [hoverVariant]: response.optimized })))
      .catch(keepMetricsOnly)
  }, [hoverVariant, variantPlans, kernelView])

  const hovered = operationDisplay?.plan ?? (hoverVariant && hoverVariant !== currentPlanId ? variantPlans[hoverVariant] ?? null : null)
  const hoveredRoutes = useMemo(
    () => (hovered && operationDisplay === null ? Object.fromEntries(hovered.routes.map((route) => [route.engineer_id, route.stops.map((stop) => stop.order_id)])) : null),
    [hovered, operationDisplay],
  )

  return { hoverVariant, setHoverVariant, variantPlans, setVariantPlans, hovered, hoveredRoutes, operationDisplay }
}
