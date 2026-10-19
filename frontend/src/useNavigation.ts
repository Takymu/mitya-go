import { useCallback, useState } from 'react'

import type { MapMode, Tab } from './types'
import type { useMapInteraction } from './useMapInteraction'
import type { useVariantDetails } from './useVariantDetails'

interface NavigationInput {
  map: ReturnType<typeof useMapInteraction>
  details: ReturnType<typeof useVariantDetails>
}

export function useNavigation({ map, details }: NavigationInput) {
  const [tab, setTab] = useState<Tab>('map')
  const [mapMode, setMapMode] = useState<MapMode>('plan')

  const switchMapMode = useCallback(
    (mode: MapMode) => {
      setMapMode(mode)
      map.clearMap()
    },
    [map.clearMap],
  )

  const switchTab = useCallback(
    (next: Tab) => {
      setTab(next)
      map.clearMap()
      details.close()
    },
    [map.clearMap, details.close],
  )

  const goToOrder = useCallback(
    (id: string) => {
      setTab('map')
      setMapMode('plan')
      map.focusOrder(id)
    },
    [map.focusOrder],
  )

  const compareVariant = (planId: string) => {
    if (tab === 'schedule') {
      switchTab('map')
    }
    details.toggle(planId)
  }

  return { tab, setTab, mapMode, setMapMode, switchMapMode, switchTab, goToOrder, compareVariant }
}
