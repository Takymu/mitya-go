import { createContext, useContext, useRef, useState, type ReactNode } from 'react'

import { useCommand } from '../commands/registry'
import { stopsByOrder } from '../derive'
import type { LatLon } from '../geo'
import { useT } from '../i18n/I18nProvider'
import { departureMin } from '../time'
import { BASELINE } from '../useComparedPlans'
import { useEditor } from './editor-context'

export type ObjectKind = 'order' | 'engineer' | 'address'

type ObjectRequest = { kind: ObjectKind; id: string; action: string }

interface ObjectActions {
  request: ObjectRequest | null
  pinned: ReadonlySet<string>
  consume: (request: ObjectRequest) => boolean
}

const ObjectActionContext = createContext<ObjectActions>({ request: null, pinned: new Set(), consume: () => false })

export function useObjectAction(kind: ObjectKind, id: string) {
  const { request, consume } = useContext(ObjectActionContext)
  const pending = request?.kind === kind && request.id === id ? request : null
  return { request: pending, consume: () => pending !== null && consume(pending) }
}

export function useObjectPinned(id: string): boolean {
  return useContext(ObjectActionContext).pinned.has(id)
}

export function ObjectCommands({ children }: { children: ReactNode }) {
  const editor = useEditor()
  const t = useT()
  const [request, setRequest] = useState<ObjectRequest | null>(null)
  const pending = useRef<ObjectRequest | null>(null)
  const [copyError, setCopyError] = useState(false)
  const scenario = editor.view.workspaceScenario
  const plan = editor.view.workspacePlan
  const refs = plan ? stopsByOrder(plan) : {}
  const editable = !editor.busy && !editor.review && !editor.hoverPlan && !editor.view.simMode && plan !== null && plan.id === editor.plan?.id
  const orderId = (arg: unknown) => typeof arg === 'string' ? arg : editor.selection.orders[0]
  const engineerId = (arg: unknown) => typeof arg === 'string' ? arg : editor.selection.engineers[0]
  const order = (arg: unknown) => scenario?.orders.find((item) => item.id === orderId(arg))
  const engineer = (arg: unknown) => scenario?.engineers.find((item) => item.id === engineerId(arg))
  const movable = (arg: unknown) => {
    const item = order(arg)
    const ref = item ? refs[item.id] : undefined
    return Boolean(editable && item && !item.attributes?.cancelled_at && !ref?.stop.locked && (editor.now === null || !ref || departureMin(ref.stop) > editor.now))
  }
  const open = (kind: 'order' | 'engineer', id: string) => {
    if (kind === 'order') {
      editor.selectOrder(id)
    } else {
      editor.selectEngineer(id)
    }
    if (!editor.panels.right.open) {
      editor.panels.toggle('right')
    }
  }
  const ask = (kind: 'order' | 'engineer', id: string, action: string) => {
    open(kind, id)
    pending.current = { kind, id, action }
    setRequest(pending.current)
  }
  const consume = (item: ObjectRequest) => {
    if (pending.current !== item) {
      return false
    }
    pending.current = null
    setRequest(null)
    return true
  }
  const copy = (value: string) => {
    setCopyError(false)
    void navigator.clipboard.writeText(value).catch(() => setCopyError(true))
  }
  const address = (arg: unknown) => {
    if (typeof arg === 'object' && arg !== null && 'address' in arg && typeof arg.address === 'string') {
      return arg.address
    }
    return order(arg)?.address
  }
  const addressPoint = (arg: unknown): LatLon | null => {
    if (typeof arg === 'object' && arg !== null && 'point' in arg && Array.isArray(arg.point) && arg.point.length === 2 && arg.point.every((value) => typeof value === 'number' && Number.isFinite(value))) {
      return arg.point as LatLon
    }
    return null
  }
  const customAddress = (arg: unknown) => typeof arg === 'object' && arg !== null && 'address' in arg

  useCommand({ id: 'object.order.open', title: t('ui.shell.context.order.open'), available: (arg) => Boolean(order(arg)), run: (arg) => open('order', orderId(arg)!) })
  useCommand({ id: 'object.order.map', title: t('ui.shell.context.order.map'), available: (arg) => Boolean(order(arg)), run: (arg) => editor.map.focusOrder(orderId(arg)!) })
  useCommand({ id: 'object.order.transfer', title: t('ui.shell.context.order.transfer'), available: movable, run: (arg) => ask('order', orderId(arg)!, 'transfer') })
  useCommand({ id: 'object.order.pin', title: t('ui.shell.context.order.pin'), available: (arg) => !editor.busy && !editor.review && Boolean(order(arg)), run: (arg) => editor.actions.togglePinned(orderId(arg)!) })
  useCommand({ id: 'object.order.unassign', title: t('ui.shell.context.order.unassign'), available: (arg) => movable(arg) && Boolean(refs[orderId(arg)!]), run: (arg) => ask('order', orderId(arg)!, 'unassign') })
  useCommand({ id: 'object.order.tags', title: t('ui.shell.context.order.tags'), available: (arg) => editor.tags.enabled && Boolean(order(arg)), run: (arg) => ask('order', orderId(arg)!, 'tags') })
  useCommand({ id: 'object.order.copy', title: t('ui.shell.context.order.copy'), available: (arg) => Boolean(order(arg)) && Boolean(navigator.clipboard), run: (arg) => copy(orderId(arg)!) })
  useCommand({ id: 'object.engineer.open', title: t('ui.shell.context.engineer.open'), available: (arg) => Boolean(engineer(arg)), run: (arg) => open('engineer', engineerId(arg)!) })
  useCommand({ id: 'object.engineer.route', title: t('ui.shell.context.engineer.route'), available: (arg) => Boolean(engineer(arg) && plan), run: (arg) => editor.map.selectEngineer(engineerId(arg)!) })
  useCommand({ id: 'object.engineer.compare', title: t('ui.shell.context.engineer.compare'), available: (arg) => !editor.busy && !editor.review && Boolean(engineer(arg) && plan), run: (arg) => { editor.selectEngineer(engineerId(arg)!); editor.actions.compare(BASELINE, plan!.id) } })
  useCommand({ id: 'object.engineer.link', title: t('ui.shell.context.engineer.link'), available: (arg) => !editor.busy && editor.kernelDayId !== null && editor.kernel.enabled('engineer-link') && Boolean(engineer(arg) && plan), run: (arg) => ask('engineer', engineerId(arg)!, 'link') })
  useCommand({ id: 'object.engineer.tags', title: t('ui.shell.context.engineer.tags'), available: (arg) => editor.tags.enabled && Boolean(engineer(arg) && plan), run: (arg) => ask('engineer', engineerId(arg)!, 'tags') })
  useCommand({ id: 'object.engineer.copy', title: t('ui.shell.context.engineer.copy'), available: (arg) => Boolean(engineer(arg)) && Boolean(navigator.clipboard), run: (arg) => copy(engineer(arg)!.name) })
  useCommand({ id: 'object.address.map', title: t('ui.shell.context.address.map'), available: (arg) => Boolean(addressPoint(arg) || (!customAddress(arg) && order(arg))), run: (arg) => {
    const point = addressPoint(arg)
    if (point) {
      editor.map.focusPlace(point)
    } else {
      editor.map.focusOrder(orderId(arg)!)
    }
  } })
  useCommand({ id: 'object.address.copy', title: t('ui.shell.context.address.copy'), available: (arg) => Boolean(address(arg)) && Boolean(navigator.clipboard), run: (arg) => copy(address(arg)!) })

  return (
    <ObjectActionContext.Provider value={{ request, consume, pinned: editor.required }}>
      {children}
      {copyError && <div className="sh-context-error note bad" role="alert">{t('ui.shell.context.copy.failed')}</div>}
    </ObjectActionContext.Provider>
  )
}
