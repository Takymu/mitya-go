import { useState, type KeyboardEvent, type MouseEvent } from 'react'

import { runCommand, useCommandList } from '../commands/registry'
import { useT } from '../i18n/I18nProvider'
import type { LatLon } from '../geo'
import { useObjectPinned } from './ObjectCommands'
import { ContextMenu } from './ContextMenu'

export type ObjectContextTarget = { kind: 'order' | 'engineer' | 'address'; id: string; address?: string; point?: LatLon }

type MenuTarget = ObjectContextTarget & { x: number; y: number; returnFocus: HTMLElement }

export function useObjectContextMenu() {
  const [target, setTarget] = useState<MenuTarget | null>(null)
  const commands = useCommandList()
  const t = useT()
  const pinned = useObjectPinned(target?.id ?? '')
  const close = () => setTarget(null)
  const open = (event: MouseEvent<HTMLElement> | KeyboardEvent<HTMLElement>, object: ObjectContextTarget) => {
    event.preventDefault()
    event.stopPropagation()
    const element = event.target instanceof Element ? event.target.closest<HTMLElement>('[data-context-kind]') ?? event.currentTarget : event.currentTarget
    const returnFocus = element.tabIndex >= 0 ? element : element.querySelector<HTMLElement>('button, a[href], [tabindex="0"]') ?? element
    const box = returnFocus.getBoundingClientRect()
    const point = 'clientX' in event ? { x: event.clientX, y: event.clientY } : { x: box.left, y: box.bottom }
    setTarget({ ...object, ...point, returnFocus })
  }
  const onContextMenu = (event: MouseEvent<HTMLElement>, object: ObjectContextTarget) => open(event, object)
  const onKeyDown = (event: KeyboardEvent<HTMLElement>, object: ObjectContextTarget) => {
    if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
      open(event, object)
    }
  }
  const objectOf = (event: MouseEvent<HTMLElement> | KeyboardEvent<HTMLElement>): ObjectContextTarget | null => {
    const element = event.target instanceof Element ? event.target.closest<HTMLElement>('[data-context-kind]') : null
    const kind = element?.dataset.contextKind
    const id = element?.dataset.contextId
    if (!element || !event.currentTarget.contains(element) || !id || (kind !== 'order' && kind !== 'engineer' && kind !== 'address')) {
      return null
    }
    const object: ObjectContextTarget = { kind, id }
    if (kind === 'address' && element.dataset.contextAddress !== undefined) {
      object.address = element.dataset.contextAddress
      const { contextLat, contextLon } = element.dataset
      if (contextLat && contextLon && Number.isFinite(Number(contextLat)) && Number.isFinite(Number(contextLon))) {
        object.point = [Number(contextLat), Number(contextLon)]
      }
    }
    return object
  }
  const handlers = {
    onContextMenu: (event: MouseEvent<HTMLElement>) => {
      const object = objectOf(event)
      if (object) {
        onContextMenu(event, object)
      }
    },
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => {
      const object = objectOf(event)
      if (object) {
        onKeyDown(event, object)
      }
    },
  }
  const menu = target && (
    <ContextMenu label={target.id} {...target} onClose={close}>
      {objectMenuCommands(target.kind).map((action) => {
        const id = `object.${target.kind}.${action}`
        const command = commands.find((entry) => entry.id === id)
        const arg = target.kind === 'address' && target.address !== undefined ? target : target.id
        return <button key={id} type="button" role="menuitem" disabled={!command || command.enabled === false || command.available?.(arg) === false} onClick={() => runCommand(id, arg)}>{t(`ui.shell.context.${target.kind}.${action === 'pin' && pinned ? 'unpin' : action}`)}</button>
      })}
    </ContextMenu>
  )

  return { handlers, menu }
}

function objectMenuCommands(kind: ObjectContextTarget['kind']): string[] {
  if (kind === 'address') {
    return ['map', 'copy']
  }
  if (kind === 'engineer') {
    return ['open', 'route', 'compare', 'link', 'tags', 'copy']
  }
  return ['open', 'map', 'transfer', 'pin', 'unassign', 'tags', 'copy']
}
