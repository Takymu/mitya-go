import { useState, type KeyboardEvent, type MouseEvent } from 'react'

interface ContextTarget {
  x: number
  y: number
  returnFocus: HTMLElement
}

export function useContextTarget() {
  const [target, setTarget] = useState<ContextTarget | null>(null)
  const onClick = (event: MouseEvent<HTMLElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    setTarget({ x: box.left, y: box.bottom, returnFocus: event.currentTarget })
  }
  const onContextMenu = (event: MouseEvent<HTMLElement>) => {
    event.preventDefault()
    event.stopPropagation()
    const returnFocus = event.currentTarget.querySelector<HTMLElement>('button') ?? event.currentTarget
    setTarget({ x: event.clientX, y: event.clientY, returnFocus })
  }
  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== 'ContextMenu' && !(event.shiftKey && event.key === 'F10')) {
      return
    }
    event.preventDefault()
    event.stopPropagation()
    const returnFocus = event.target as HTMLElement
    const box = returnFocus.getBoundingClientRect()
    setTarget({ x: box.left, y: box.bottom, returnFocus })
  }

  return { target, close: () => setTarget(null), onClick, onContextMenu, onKeyDown }
}
