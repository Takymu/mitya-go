import { useCallback, useEffect, useMemo, useState } from 'react'

import { WORKSPACES, type Workspace } from './editor-context'

export type Side = 'left' | 'right'

export interface PanelSize {
  open: boolean
  width: number
}

export interface PanelLayout {
  left: PanelSize
  right: PanelSize
  toggle: (side: Side) => void
  resize: (side: Side, width: number) => void
  reset: (side: Side) => void
}

type KeyStore = Pick<Storage, 'getItem' | 'setItem'>

export const PANEL_LIMITS: Record<Side, { min: number; max: number; initial: number }> = {
  left: { min: 200, max: 440, initial: 264 },
  right: { min: 300, max: 560, initial: 360 },
}

export function clampWidth(side: Side, width: number): number {
  const { min, max, initial } = PANEL_LIMITS[side]
  if (!Number.isFinite(width)) {
    return initial
  }

  return Math.round(Math.min(max, Math.max(min, width)))
}

const NARROW_SCREEN = 1366
const NARROW_LEFT = 220

export function defaultPanel(side: Side, workspace: Workspace, screenWidth: number): PanelSize {
  const open = side === 'right' || workspace === 'planning'
  const width = side === 'left' && screenWidth < NARROW_SCREEN ? NARROW_LEFT : PANEL_LIMITS[side].initial
  return { open, width }
}

export function readPanel(store: KeyStore | null, side: Side, workspace: Workspace, screenWidth: number): PanelSize {
  const fallback = defaultPanel(side, workspace, screenWidth)
  let text: string | null = null
  try {
    text = store?.getItem(panelKey(side, workspace)) ?? null
  } catch {
    return fallback
  }
  if (text === null) {
    return fallback
  }

  const stored = parseSize(text)
  if (stored === null) {
    return fallback
  }

  return { open: stored.open, width: clampWidth(side, stored.width) }
}

export function writePanel(store: KeyStore | null, side: Side, workspace: Workspace, size: PanelSize): void {
  try {
    store?.setItem(panelKey(side, workspace), JSON.stringify(size))
  } catch {
    return
  }
}

type WorkspacePanels = Record<Side, PanelSize>

export function usePanelLayout(workspace: Workspace): PanelLayout {
  const [layouts, setLayouts] = useState(readLayouts)
  const { left, right } = layouts[workspace]

  useEffect(() => {
    writePanel(browserStore(), 'left', workspace, left)
    writePanel(browserStore(), 'right', workspace, right)
  }, [workspace, left, right])

  const update = useCallback(
    (side: Side, change: (size: PanelSize) => PanelSize) =>
      setLayouts((all) => ({ ...all, [workspace]: { ...all[workspace], [side]: change(all[workspace][side]) } })),
    [workspace],
  )
  const toggle = useCallback((side: Side) => update(side, (size) => ({ ...size, open: !size.open })), [update])
  const resize = useCallback((side: Side, width: number) => update(side, (size) => ({ ...size, width: clampWidth(side, width) })), [update])
  const reset = useCallback(
    (side: Side) => update(side, (size) => ({ ...size, width: defaultPanel(side, workspace, screenWidth()).width })),
    [update, workspace],
  )

  return useMemo(() => ({ left, right, toggle, resize, reset }), [left, right, toggle, resize, reset])
}

function readLayouts(): Record<Workspace, WorkspacePanels> {
  const store = browserStore()
  const width = screenWidth()
  const entries = WORKSPACES.map((workspace) => [workspace, { left: readPanel(store, 'left', workspace, width), right: readPanel(store, 'right', workspace, width) }])
  return Object.fromEntries(entries) as Record<Workspace, WorkspacePanels>
}

function screenWidth(): number {
  return typeof window === 'undefined' ? Infinity : window.innerWidth
}

function panelKey(side: Side, workspace: Workspace): string {
  return `layout:${side}:${workspace}`
}

function parseSize(text: string): PanelSize | null {
  try {
    const value = JSON.parse(text) as Partial<PanelSize> | null
    if (typeof value?.open !== 'boolean' || typeof value.width !== 'number') {
      return null
    }
    return { open: value.open, width: value.width }
  } catch {
    return null
  }
}

function browserStore(): KeyStore | null {
  try {
    return window.localStorage
  } catch {
    return null
  }
}
