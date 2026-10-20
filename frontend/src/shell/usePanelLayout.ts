import { useCallback, useEffect, useMemo, useState } from 'react'

import { WORKSPACES, type Workspace } from './editor-context'

export type Side = 'left' | 'right'
export type PanelName = Side | 'bottom'

export interface PanelSize {
  open: boolean
  size: number
}

export interface PanelLayout {
  left: PanelSize
  right: PanelSize
  bottom: PanelSize
  toggle: (panel: PanelName) => void
  resize: (panel: PanelName, size: number) => void
  reset: (panel: PanelName) => void
}

type KeyStore = Pick<Storage, 'getItem' | 'setItem'>

export const PANEL_LIMITS: Record<PanelName, { min: number; max: number; initial: number }> = {
  left: { min: 200, max: 440, initial: 264 },
  right: { min: 300, max: 560, initial: 360 },
  bottom: { min: 180, max: 4000, initial: 340 },
}

export function clampSize(panel: PanelName, size: number): number {
  const { min, max, initial } = PANEL_LIMITS[panel]
  if (!Number.isFinite(size)) {
    return initial
  }

  return Math.round(Math.min(max, Math.max(min, size)))
}

const NARROW_SCREEN = 1366
const NARROW_LEFT = 220
const NARROW_BOTTOM = 260
const LOW_SCREEN = 760

export function defaultPanel(panel: PanelName, workspace: Workspace, screenWidth: number, screenHeight = Infinity): PanelSize {
  if (panel === 'bottom') {
    const open = workspace !== 'analysis' && screenHeight >= LOW_SCREEN
    return { open, size: screenWidth < NARROW_SCREEN ? NARROW_BOTTOM : PANEL_LIMITS.bottom.initial }
  }

  const open = panel === 'right' || workspace === 'planning'
  const size = panel === 'left' && screenWidth < NARROW_SCREEN ? NARROW_LEFT : PANEL_LIMITS[panel].initial
  return { open, size }
}

export function readPanel(store: KeyStore | null, side: PanelName, workspace: Workspace, screenWidth: number, screenHeight = Infinity): PanelSize {
  const fallback = defaultPanel(side, workspace, screenWidth, screenHeight)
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

  return { open: stored.open, size: clampSize(side, stored.size) }
}

export function writePanel(store: KeyStore | null, panel: PanelName, workspace: Workspace, size: PanelSize): void {
  try {
    store?.setItem(panelKey(panel, workspace), JSON.stringify(size))
  } catch {
    return
  }
}

type WorkspacePanels = Record<PanelName, PanelSize>

export function usePanelLayout(workspace: Workspace): PanelLayout {
  const [layouts, setLayouts] = useState(readLayouts)
  const { left, right, bottom } = layouts[workspace]

  useEffect(() => {
    writePanel(browserStore(), 'left', workspace, left)
    writePanel(browserStore(), 'right', workspace, right)
    writePanel(browserStore(), 'bottom', workspace, bottom)
  }, [workspace, left, right, bottom])

  const update = useCallback(
    (panel: PanelName, change: (size: PanelSize) => PanelSize) =>
      setLayouts((all) => {
        const next = change(all[workspace][panel])
        const shared = panel === 'bottom' ? WORKSPACES : [workspace]
        return { ...all, ...Object.fromEntries(shared.map((name) => [name, { ...all[name], [panel]: next }])) }
      }),
    [workspace],
  )
  const toggle = useCallback((panel: PanelName) => update(panel, (size) => ({ ...size, open: !size.open })), [update])
  const resize = useCallback((panel: PanelName, size: number) => update(panel, (current) => ({ ...current, size: clampSize(panel, size) })), [update])
  const reset = useCallback(
    (panel: PanelName) => update(panel, (current) => ({ ...current, size: defaultPanel(panel, workspace, screenWidth(), screenHeight()).size })),
    [update, workspace],
  )

  return useMemo(() => ({ left, right, bottom, toggle, resize, reset }), [left, right, bottom, toggle, resize, reset])
}

function readLayouts(): Record<Workspace, WorkspacePanels> {
  const store = browserStore()
  const width = screenWidth()
  const height = screenHeight()
  const entries = WORKSPACES.map((workspace) => [
    workspace,
    {
      left: readPanel(store, 'left', workspace, width),
      right: readPanel(store, 'right', workspace, width),
      bottom: readPanel(store, 'bottom', workspace, width, height),
    },
  ])
  return Object.fromEntries(entries) as Record<Workspace, WorkspacePanels>
}

function screenWidth(): number {
  return typeof window === 'undefined' ? Infinity : window.innerWidth
}

function screenHeight(): number {
  return typeof window === 'undefined' ? Infinity : window.innerHeight
}

function panelKey(panel: PanelName, workspace: Workspace): string {
  return panel === 'bottom' ? 'layout:bottom' : `layout:${panel}:${workspace}`
}

function parseSize(text: string): PanelSize | null {
  try {
    const value = JSON.parse(text) as Partial<PanelSize> | null
    if (typeof value?.open !== 'boolean' || typeof value.size !== 'number') {
      return null
    }
    return { open: value.open, size: value.size }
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
