import { ArrowRightLeft, Copy, ExternalLink, List, MapPin, MapPinOff, Pin, PinOff, Route, Ruler, TriangleAlert } from 'lucide-react'
import { flushSync } from 'react-dom'

import { runCommand } from '../commands/registry'
import { EMERGENCY_TOOL } from '../day/emergency-tool'
import { displayAddress } from '../derive'
import { haversineKm, orderPoint, startPoint, type LatLon } from '../geo'
import { useT } from '../i18n/I18nProvider'
import { formatNumber } from '../i18n/format'
import { ContextMenu } from '../shell/ContextMenu'
import { useEditor } from '../shell/editor-context'
import type { EngineerState } from '../sim'
import { useSlotContext } from '../slots/Slot'
import { MOVE_TOOL, RULER_TOOL, UNASSIGN_TOOL } from '../tools/builtin-tools'
import { addRulerPoint, settleRuler } from '../tools/ruler-store'
import { SELECT_TOOL, setActiveTool, useTools } from '../tools/registry'
import type { Scenario } from '../types'
import type { MapMenuTarget } from '../useMapInteraction'
import { departureMin } from '../time'

interface MapContextMenuProps {
  target: MapMenuTarget
  onClose: () => void
  onInspect: (point: LatLon) => void
  onCopy: (point: LatLon) => void
  isolated: string | null
  onIsolate: (id: string | null) => void
}

export function MapContextMenu({ target, onClose, onInspect, onCopy, isolated, onIsolate }: MapContextMenuProps) {
  const editor = useEditor()
  const { workspace, actions, panels, required, plan, compared, view, busy, sim } = editor
  const { props } = useSlotContext()
  const tools = useTools(workspace)
  const t = useT()
  const { kind, id, point } = target
  const shownPlan = view.workspacePlan
  const baseline = shownPlan ? compared.byId[shownPlan.id]?.baseline : null
  const stop = kind === 'order' ? shownPlan?.routes.flatMap((route) => route.stops).find((visit) => visit.order_id === id) : null
  const locked = stop?.locked || (stop && editor.now !== null && departureMin(stop) <= editor.now)
  const editable = !busy && workspace === 'planning' && plan !== null && shownPlan?.id === plan.id && !view.shownRoutes && !locked
  const openCard = () => {
    setActiveTool(SELECT_TOOL)
    if (kind === 'order' && id) {
      editor.selectOrder(id)
    } else if (id) {
      editor.selectEngineer(id)
    }
    if (!panels.right.open) {
      panels.toggle('right')
    }
  }
  const orderTool = (toolId: string) => {
    if (!id) {
      return
    }
    flushSync(() => setActiveTool(toolId))
    tools.find((tool) => tool.id === toolId)?.onOrderClick?.(id, props)
  }

  return (
    <ContextMenu label={t('ui.map.context.title')} x={target.x} y={target.y} returnFocus={target.returnFocus} onClose={onClose}>
      {kind === 'point' ? <>
        <button type="button" role="menuitem" onClick={() => onInspect(point)}><MapPin className="tl-icon" aria-hidden="true" />{t('ui.map.context.here')}</button>
        <button type="button" role="menuitem" onClick={() => {
          flushSync(() => setActiveTool(RULER_TOOL))
          settleRuler()
          addRulerPoint({ lat: point[0], lon: point[1] })
        }}><Ruler className="tl-icon" aria-hidden="true" />{t('ui.map.context.ruler')}</button>
        <button type="button" role="menuitem" onClick={() => onCopy(point)}><Copy className="tl-icon" aria-hidden="true" />{t('ui.map.context.copy')}</button>
        {workspace === 'day' && <>
          <div role="separator" />
          <button type="button" role="menuitem" disabled={busy || sim.busy || !view.workspacePlan || !tools.some((tool) => tool.id === EMERGENCY_TOOL)} onClick={() => {
            tools.find((tool) => tool.id === EMERGENCY_TOOL)?.onMapClick?.({ lat: point[0], lon: point[1] }, props)
          }}><TriangleAlert className="tl-icon" aria-hidden="true" />{t('ui.map.context.emergency')}</button>
        </>}
      </> : <>
        <button type="button" role="menuitem" onClick={openCard}><ExternalLink className="tl-icon" aria-hidden="true" />{t('ui.map.context.open')}</button>
        {kind === 'order' && id ? <>
          <div role="separator" />
          <button type="button" role="menuitem" disabled={!editable || !tools.some((tool) => tool.id === MOVE_TOOL)} onClick={() => orderTool(MOVE_TOOL)}><ArrowRightLeft className="tl-icon" aria-hidden="true" />{t('ui.map.context.transfer')}</button>
          <button type="button" role="menuitem" disabled={!editable} onClick={() => actions.togglePinned(id)}>{required.has(id) ? <PinOff className="tl-icon" aria-hidden="true" /> : <Pin className="tl-icon" aria-hidden="true" />}{t(required.has(id) ? 'ui.map.context.unpin' : 'ui.map.context.pin')}</button>
          <button type="button" role="menuitem" disabled={!editable || !stop || !tools.some((tool) => tool.id === UNASSIGN_TOOL)} onClick={() => orderTool(UNASSIGN_TOOL)}><MapPinOff className="tl-icon" aria-hidden="true" />{t('ui.map.context.remove')}</button>
          <div role="separator" />
          <button type="button" role="menuitem" onClick={() => {
            runCommand('shell.lists.order', id)
          }}><List className="tl-icon" aria-hidden="true" />{t('ui.map.context.list')}</button>
        </> : id && <>
          <button type="button" role="menuitem" onClick={() => {
            editor.selectEngineer(id)
            onIsolate(isolated === id ? null : id)
          }}><Route className="tl-icon" aria-hidden="true" />{t(isolated === id ? 'ui.map.context.all-routes' : 'ui.map.context.only-route')}</button>
          {baseline && shownPlan && baseline.id !== shownPlan.id && <button type="button" role="menuitem" disabled={busy} onClick={() => {
            editor.selectEngineer(id)
            actions.compare(baseline.id, shownPlan.id)
          }}>{t('ui.map.context.compare')}</button>}
        </>}
      </>}
    </ContextMenu>
  )
}

export function MapPointDetails({ point, scenario, states, onSelectOrder, onSelectEngineer }: {
  point: LatLon
  scenario: Scenario
  states: EngineerState[]
  onSelectOrder: (id: string) => void
  onSelectEngineer: (id: string) => void
}) {
  const t = useT()
  const orders = scenario.orders.flatMap((order) => {
    const location = orderPoint(order)
    return location ? [{ order, km: haversineKm(point, location) }] : []
  }).sort((a, b) => a.km - b.km).slice(0, 3)
  const engineers = scenario.engineers.flatMap((engineer) => {
    const location = states.find((state) => state.engineerId === engineer.id)?.position ?? startPoint(engineer, scenario)
    return location ? [{ engineer, km: haversineKm(point, location) }] : []
  }).sort((a, b) => a.km - b.km).slice(0, 3)
  const distance = (km: number) => t('ui.map.context.distance', { km: formatNumber(km, 2) })

  return <div className="oc mp-point-details">
    <div className="oc-head"><span className="oc-id">{t('ui.map.context.here')}</span></div>
    <div className="oc-sub">{point.map((coordinate) => coordinate.toFixed(6)).join(', ')}</div>
    <h3>{t('ui.map.context.nearby-orders')}</h3>
    {orders.map(({ order, km }) => <div key={order.id}>
      <button type="button" className="oc-link" onClick={() => onSelectOrder(order.id)}>{order.id} · {distance(km)}</button>
      <div>{displayAddress(order.address_normalized || order.address)}</div>
      {order.district && <div className="oc-sub">{order.district}</div>}
    </div>)}
    <h3>{t('ui.map.context.nearby-engineers')}</h3>
    {engineers.map(({ engineer, km }) => <div key={engineer.id}>
      <button type="button" className="oc-link" onClick={() => onSelectEngineer(engineer.id)}>{engineer.name} · {distance(km)}</button>
    </div>)}
  </div>
}
