import { useCallback, useEffect, useMemo, useState } from 'react'

import type { ColorMode } from './colors'
import type { QueueFilter } from './lists/OrdersTable'
import type { CandidatePreview, MapFocus } from './components/MapView'
import type { PlaceFocusTarget } from './components/PlaceCard'
import { NO_FILTER, type EngineerFilter } from './engineer-filter'
import type { LatLon } from './geo'
import { activeToolId, SELECT_TOOL } from './tools/registry'

type Selection =
  | { kind: 'order'; id: string }
  | { kind: 'engineer'; ids: string[] }
  | null

const EMPTY_IDS: string[] = []

export interface MapMenuTarget {
  kind: 'point' | 'order' | 'engineer'
  id?: string
  point: LatLon
  x: number
  y: number
  returnFocus: HTMLElement
}

export function useMapContextMenu() {
  const [target, setTarget] = useState<MapMenuTarget | null>(null)
  const close = useCallback(() => setTarget(null), [])
  return { target, open: setTarget, close }
}

const isTextControl = (target: EventTarget | null) => target instanceof HTMLElement && (target.isContentEditable || ['INPUT', 'SELECT', 'TEXTAREA'].includes(target.tagName))

export function useMapInteraction() {
  const [selection, setSelection] = useState<Selection>(null)
  const [candidate, setCandidate] = useState<CandidatePreview | null>(null)
  const [focus, setFocus] = useState<MapFocus | null>(null)
  const [placeFocus, setPlaceFocus] = useState<PlaceFocusTarget | null>(null)
  const [queueFilter, setQueueFilter] = useState<QueueFilter>('all')
  const [colorMode, setColorMode] = useState<ColorMode>('engineer')
  const [hoverEngineer, setHoverEngineer] = useState<string | null>(null)
  const [engineerFilter, setEngineerFilter] = useState<EngineerFilter>(NO_FILTER)

  const selectedOrder = selection?.kind === 'order' ? selection.id : null
  const selectedEngineers = useMemo(() => (selection?.kind === 'engineer' ? selection.ids : EMPTY_IDS), [selection])
  const selectedEngineer = selectedEngineers[0] ?? null

  const selectOrder = useCallback((id: string | null) => setSelection(id ? { kind: 'order', id } : null), [])
  const selectEngineer = useCallback((id: string | null) => setSelection(id ? { kind: 'engineer', ids: [id] } : null), [])
  const selectEngineers = useCallback((ids: string[]) => setSelection(ids.length > 0 ? { kind: 'engineer', ids: [...new Set(ids)] } : null), [])
  const clearSelection = useCallback(() => setSelection(null), [])

  const clearMap = useCallback(() => {
    setCandidate(null)
    setSelection(null)
    setFocus(null)
  }, [])

  const focusOrder = useCallback((id: string) => {
    setCandidate(null)
    setSelection({ kind: 'order', id })
    setFocus((current) => ({ orderId: id, nonce: (current?.nonce ?? 0) + 1 }))
  }, [])

  const focusPlace = useCallback(
    (point: LatLon) => setPlaceFocus((current) => ({ point, nonce: (current?.nonce ?? 0) + 1 })),
    [],
  )

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented && !isTextControl(event.target) && activeToolId() === SELECT_TOOL) {
        setSelection(null)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    if (!selectedOrder) {
      setCandidate(null)
    }
  }, [selectedOrder])

  return {
    selectedOrder,
    selectedEngineer,
    selectedEngineers,
    candidate,
    setCandidate,
    focus,
    placeFocus,
    queueFilter,
    setQueueFilter,
    colorMode,
    setColorMode,
    hoverEngineer,
    setHoverEngineer,
    engineerFilter,
    setEngineerFilter,
    selectOrder,
    selectEngineer,
    selectEngineers,
    clearSelection,
    clearMap,
    focusOrder,
    focusPlace,
  }
}
