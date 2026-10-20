import { useEffect, useId, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'

import { cx } from '../classes'
import { useT } from '../i18n/I18nProvider'
import type { TagChip } from './tags-filter'

interface TagChipsProps {
  tags: TagChip[]
  onRemove?: (tag: TagChip) => void
  selected?: string[]
  className?: string
}

export function TagChips({ tags, onRemove, selected = [], className }: TagChipsProps) {
  const t = useT()
  if (tags.length === 0) {
    return null
  }
  return (
    <span className={cx('tag-chips', className)}>
      {tags.map((tag) =>
        onRemove ? (
          <button key={tag.token} type="button" className="tag-chip removable" title={tag.label} aria-label={t('ui.shell.tags.remove', { tag: tag.label })} onClick={() => onRemove(tag)}>
            <span>{tag.label}</span>
            <span className="tag-chip-x" aria-hidden>
              ×
            </span>
          </button>
        ) : (
          <span key={tag.token} className={cx('tag-chip', selected.includes(tag.token) && 'on')} title={tag.label}>
            {tag.label}
          </span>
        ),
      )}
    </span>
  )
}

export function CompactTagChips({ tags }: { tags: TagChip[] }) {
  const id = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const tooltip = useRef<HTMLSpanElement>(null)
  const [position, setPosition] = useState<CSSProperties | null>(null)
  useEffect(() => {
    if (!position) {
      return
    }
    const dismiss = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        setPosition(null)
      }
    }
    document.addEventListener('keydown', dismiss, true)
    return () => document.removeEventListener('keydown', dismiss, true)
  }, [position])
  if (tags.length === 0) {
    return null
  }
  const show = () => {
    const rect = trigger.current!.getBoundingClientRect()
    setPosition({
      left: rect.left,
      maxWidth: `min(var(--panel-right), calc(100vw - ${rect.left}px - var(--space-3)))`,
      ...(rect.top > window.innerHeight / 2 ? { bottom: window.innerHeight - rect.top } : { top: rect.bottom }),
    })
  }

  return (
    <span
      className="ls-compact-tags"
      onMouseEnter={show}
      onMouseLeave={(event) => {
        const overTooltip = event.relatedTarget instanceof Node && tooltip.current?.contains(event.relatedTarget)
        if (!overTooltip && document.activeElement !== trigger.current) {
          setPosition(null)
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        className="ls-tag-summary"
        aria-describedby={position ? id : undefined}
        onFocus={show}
        onBlur={() => setPosition(null)}
        onClick={(event) => {
          event.stopPropagation()
          show()
        }}
      >
        <span className="tag-chip">{tags[0].label}</span>
        {tags.length > 1 && <span className="tag-chip ls-tag-count">+{tags.length - 1}</span>}
      </button>
      {position && createPortal(
        <span
          ref={tooltip}
          id={id}
          role="tooltip"
          className="ls-tag-tooltip"
          style={position}
          onMouseLeave={(event) => {
            const overTrigger = event.relatedTarget instanceof Node && trigger.current?.contains(event.relatedTarget)
            if (!overTrigger && document.activeElement !== trigger.current) {
              setPosition(null)
            }
          }}
        >
          {tags.map((tag) => <span key={tag.token}>{tag.label}</span>)}
        </span>,
        document.body,
      )}
    </span>
  )
}

export function TagToggle({ tag, selected, onToggle }: { tag: TagChip; selected: boolean; onToggle: () => void }) {
  const press = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onToggle()
    }
  }
  return (
    <button type="button" className={cx('tag-chip', 'toggle', selected && 'on')} aria-pressed={selected} title={tag.label} onClick={onToggle} onKeyDown={press}>
      {tag.label}
    </button>
  )
}
