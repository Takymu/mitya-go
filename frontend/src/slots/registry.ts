/// <reference types="vite/client" />
import type { ComponentType } from 'react'
import type { UrlState } from '../kernel/types'
import type { Kernel } from '../kernel/useKernel'
import type { FrontendPlugin } from './types'

interface PluginModule {
  default?: FrontendPlugin
}

export const PLUGINS: FrontendPlugin[] = collectPlugins(
  import.meta.glob<PluginModule>('../plugins/*/index.{ts,tsx}', { eager: true }),
)

export function collectPlugins(modules: Record<string, PluginModule>): FrontendPlugin[] {
  const plugins: FrontendPlugin[] = []

  for (const path of Object.keys(modules).sort()) {
    const plugin = modules[path].default
    const parts = path.split('/')
    const folder = parts[parts.length - 2]
    if (plugin === undefined || plugin.id !== folder) {
      console.error(`Plugin module ${path} is skipped: its id "${plugin?.id}" must equal the folder name "${folder}"`)
      continue
    }
    if (plugins.some((known) => known.id === plugin.id)) {
      console.error(`Plugin module ${path} is skipped: plugin "${plugin.id}" is already registered`)
      continue
    }
    plugins.push(plugin)
  }

  return plugins
}

export function activePlugins(kernel: Kernel, plugins: FrontendPlugin[] = PLUGINS): FrontendPlugin[] {
  const shown = new Set(
    kernel.plugins.filter((status) => status.enabled && status.manifest.frontend).map((status) => status.manifest.id),
  )
  return plugins.filter((plugin) => shown.has(plugin.id))
}

export function pageFor(page: string, plugins: FrontendPlugin[] = PLUGINS): ComponentType<{ url: UrlState }> | null {
  const dot = page.indexOf('.')
  const pages = plugins.find((plugin) => plugin.id === page.slice(0, dot))?.pages
  const name = page.slice(dot + 1)
  if (dot < 0 || pages === undefined || !Object.prototype.hasOwnProperty.call(pages, name)) {
    return null
  }

  return pages[name]
}
