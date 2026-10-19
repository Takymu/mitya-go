import { Component, createContext, Suspense, useContext, useMemo, type ReactNode } from 'react'
import { KERNEL_OFF, type Kernel } from '../kernel/useKernel'
import { activePlugins, PLUGINS } from './registry'
import type { FrontendPlugin, SlotName, SlotProps } from './types'

export interface SlotContextValue {
  props: SlotProps
  kernel: Kernel
  plugins: FrontendPlugin[]
}

const NO_PROPS: SlotProps = {
  dayId: null,
  planId: null,
  planVersion: null,
  selection: { orders: [], engineers: [] },
  at: null,
  workspace: 'planning',
}

const SlotContext = createContext<SlotContextValue>({ props: NO_PROPS, kernel: KERNEL_OFF, plugins: PLUGINS })

export function SlotContextProvider({
  value,
  kernel,
  plugins = PLUGINS,
  children,
}: {
  value: SlotProps
  kernel: Kernel
  plugins?: FrontendPlugin[]
  children: ReactNode
}) {
  const context = useMemo(() => ({ props: value, kernel, plugins }), [value, kernel, plugins])
  return <SlotContext.Provider value={context}>{children}</SlotContext.Provider>
}

export function useSlotContext(): SlotContextValue {
  return useContext(SlotContext)
}

export function Slot({ name }: { name: SlotName }) {
  const { props, kernel, plugins } = useSlotContext()

  return (
    <>
      {activePlugins(kernel, plugins).map((plugin) => {
        const Contribution = plugin.slots?.[name]
        if (Contribution === undefined) {
          return null
        }
        return (
          <PluginBoundary key={`${plugin.id}:${props.planId}`} pluginId={plugin.id}>
            <Contribution {...props} />
          </PluginBoundary>
        )
      })}
    </>
  )
}

export function PluginBoundary({ pluginId, children }: { pluginId: string; children: ReactNode }) {
  return (
    <Suspense fallback={null}>
      <FailureBoundary pluginId={pluginId}>{children}</FailureBoundary>
    </Suspense>
  )
}

class FailureBoundary extends Component<{ pluginId: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch(error: unknown) {
    console.error(`Plugin "${this.props.pluginId}" failed to draw and is hidden`, error)
  }

  render() {
    return this.state.failed ? null : this.props.children
  }
}
