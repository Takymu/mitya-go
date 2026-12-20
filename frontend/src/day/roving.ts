import type { KeyboardEvent } from 'react'

const STEPS: Record<string, number> = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }

export function steppedIndex(key: string, index: number, length: number): number | null {
  const step = STEPS[key]
  if (step === undefined || length === 0) {
    return null
  }
  return (index + step + length) % length
}

export function moveRadio<T>(event: KeyboardEvent<HTMLElement>, options: T[], current: T, choose: (next: T) => void): void {
  const next = steppedIndex(event.key, options.indexOf(current), options.length)
  if (next === null) {
    return
  }
  event.preventDefault()
  choose(options[next])
  const sibling = event.currentTarget.parentElement?.children[next]
  if (sibling instanceof HTMLElement) {
    sibling.focus()
  }
}
