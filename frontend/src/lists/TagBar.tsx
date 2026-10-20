import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { Filter } from 'lucide-react'

import { useT } from '../i18n/I18nProvider'
import { TagChips, TagToggle } from './TagChips'
import { groupedTags, toggledTag, type TagChip, type TagGroupId } from './tags-filter'

interface TagBarProps {
  tags: TagChip[]
  selected: string[]
  onChange: (tags: string[]) => void
  children?: ReactNode
}

const SECTIONS: { id: string; groups: TagGroupId[] }[] = [
  { id: 'skill', groups: ['skill'] },
  { id: 'transport', groups: ['transport'] },
  { id: 'tags', groups: ['district', 'work', 'priority', 'own'] },
  { id: 'status', groups: ['status'] },
]

export function TagBar({ tags, selected, onChange, children }: TagBarProps) {
  const t = useT()
  const id = useId()
  const box = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [above, setAbove] = useState(true)
  const groups = groupedTags(tags)
  const applied = selected.map((token) => tags.find((tag) => tag.token === token) ?? {
    token,
    group: token.slice(0, token.indexOf(':')) as TagGroupId,
    label: token.slice(token.indexOf(':') + 1),
  })

  useLayoutEffect(() => {
    if (open && trigger.current) {
      setAbove(trigger.current.getBoundingClientRect().top > window.innerHeight / 2)
    }
  }, [open])

  useEffect(() => {
    if (!open) {
      return
    }
    panel.current?.querySelector<HTMLButtonElement>('[aria-pressed]')?.focus()
    const dismiss = (event: PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        setOpen(false)
        trigger.current?.focus()
      }
    }
    const resize = () => setOpen(false)
    window.addEventListener('resize', resize)
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('keydown', escape)
    return () => {
      window.removeEventListener('resize', resize)
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  if (groups.length === 0 && applied.length === 0 && !children) {
    return null
  }

  return (
    <div ref={box} className="ls-tags" role="group" aria-label={t('ui.shell.filters.title')}>
      <button ref={trigger} type="button" className="ls-filter-trigger" aria-expanded={open} aria-label={t('ui.shell.filters.count', { count: applied.length })} aria-controls={`${id}-panel`} onClick={() => setOpen((previous) => !previous)}>
        <Filter className="glyph" strokeWidth="var(--line-2)" aria-hidden />
        {t('ui.shell.filters.title')}
        <span className="ls-filter-count">{applied.length}</span>
      </button>
      {children}
      <TagChips tags={applied} onRemove={(tag) => onChange(selected.filter((token) => token !== tag.token))} className="ls-applied-filters" />
      {applied.length > 0 && <button type="button" className="ls-tags-clear" onClick={() => onChange([])}>{t('ui.shell.filters.clear')}</button>}
      {open && (
        <div ref={panel} id={`${id}-panel`} className={`ls-filter-panel${above ? '' : ' below'}`} role="region" aria-label={t('ui.shell.filters.title')}>
          <div className="ls-filter-head">
            <span>{t('ui.shell.filters.title')}</span>
            <button type="button" className="ls-tags-clear" onClick={() => { setOpen(false); trigger.current?.focus() }}>{t('ui.shell.filters.close')}</button>
          </div>
          <div className="ls-filter-sections">
            {SECTIONS.map((section) => {
              const sectionGroups = groups.filter(([group]) => section.groups.includes(group))
              return sectionGroups.length > 0 ? (
                <fieldset key={section.id} className="ls-filter-section">
                  <legend>{t(`ui.shell.filters.section.${section.id}`)}</legend>
                  {sectionGroups.map(([group, items]) => (
                    <div key={group} className="ls-tag-group" role="group" aria-label={t(`ui.shell.tags.group.${group}`)}>
                      {section.id === 'tags' && <span className="ls-tag-group-title">{t(`ui.shell.tags.group.${group}`)}</span>}
                      {items.map((tag) => <TagToggle key={tag.token} tag={tag} selected={selected.includes(tag.token)} onToggle={() => onChange(toggledTag(selected, tag.token))} />)}
                    </div>
                  ))}
                </fieldset>
              ) : null
            })}
          </div>
        </div>
      )}
    </div>
  )
}
