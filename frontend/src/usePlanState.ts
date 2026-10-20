import { useRef, useState } from 'react'

import type { EventRecord } from './derive'
import type { Matched, MineVariant, Plan, Scenario, Variant } from './types'

interface PreEvent {
  variants: Variant[]
  mine: MineVariant | null
}

export type PlanState = ReturnType<typeof usePlanState>

export function usePlanState() {
  const [preview, setPreview] = useState<Scenario | null>(null)

  const [initial, setInitial] = useState<Matched | null>(null)
  const [plan, setPlan] = useState<Plan | null>(null)
  const [scenario, setScenario] = useState<Scenario | null>(null)
  const [undoPlanId, setUndoPlanId] = useState<string | null>(null)
  const [undoAt, setUndoAt] = useState<string | null>(null)
  const [editNotice, setEditNotice] = useState<string | null>(null)
  const operationalClock = useRef<string | null>(null)
  const pauseSimulation = useRef(() => {})
  const [history, setHistory] = useState<EventRecord[]>([])

  const [variants, setVariants] = useState<Variant[]>([])
  const [mine, setMine] = useState<MineVariant | null>(null)
  const [eventRecords, setEventRecords] = useState<Record<string, EventRecord>>({})

  const selectVariantRef = useRef<(planId: string) => Promise<void>>(async () => {})
  const planRef = useRef<Plan | null>(null)
  planRef.current = plan
  const historyRef = useRef<EventRecord[]>([])
  historyRef.current = history
  const preEventRef = useRef<PreEvent | null>(null)

  return {
    preview,
    setPreview,
    initial,
    setInitial,
    plan,
    setPlan,
    scenario,
    setScenario,
    undoPlanId,
    setUndoPlanId,
    undoAt,
    setUndoAt,
    editNotice,
    setEditNotice,
    operationalClock,
    pauseSimulation,
    history,
    setHistory,
    variants,
    setVariants,
    mine,
    setMine,
    eventRecords,
    setEventRecords,
    selectVariantRef,
    planRef,
    historyRef,
    preEventRef,
  }
}
