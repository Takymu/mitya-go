import { useEffect } from 'react'

import { useStoredChoice } from '../useStoredChoice'

export const THEMES = ['light', 'dark', 'system'] as const
export type Theme = (typeof THEMES)[number]

export const CORNERS = ['sharp', 'soft'] as const
export type Corners = (typeof CORNERS)[number]

const DARK_QUERY = '(prefers-color-scheme: dark)'

export function useTheme() {
  const [theme, setTheme] = useStoredChoice<Theme>('ui-theme', THEMES, 'light')

  useEffect(() => followTheme(theme, document.documentElement, window.matchMedia(DARK_QUERY)), [theme])

  return [theme, setTheme] as const
}

export function useCorners() {
  const [corners, setCorners] = useStoredChoice<Corners>('ui-radius', CORNERS, 'sharp')

  useEffect(() => {
    document.documentElement.dataset.radius = corners
  }, [corners])

  return [corners, setCorners] as const
}

export function followTheme(theme: Theme, root: HTMLElement, system: MediaQueryList): () => void {
  const apply = () => {
    root.dataset.theme = shownTheme(theme, system.matches)
  }

  apply()
  system.addEventListener('change', apply)

  return () => system.removeEventListener('change', apply)
}

function shownTheme(theme: Theme, systemIsDark: boolean): 'light' | 'dark' {
  if (theme !== 'system') {
    return theme
  }
  return systemIsDark ? 'dark' : 'light'
}
