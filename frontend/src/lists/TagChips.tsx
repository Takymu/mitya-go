import type { KeyboardEvent } from 'react'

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
