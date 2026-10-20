import { useEffect, useMemo, useRef, useState } from 'react'

import { useObjectAction } from '../shell/ObjectCommands'
import { useT } from '../i18n/I18nProvider'
import { TagChips } from '../lists/TagChips'
import { ownTags, sameTag, uniqueTags, type TagChip } from '../lists/tags-filter'
import { NO_DAY_TAGS, type DayTags } from '../lists/use-day-tags'
import { useEditor } from '../shell/editor-context'

export function TagEditor({ kind, id, compact = false }: { kind: 'order' | 'engineer'; id: string; compact?: boolean }) {
  const { tags: found } = useEditor()
  const { request, consume } = useObjectAction(kind, id)
  const tags = found ?? NO_DAY_TAGS
  const t = useT()
  const [value, setValue] = useState('')
  const [open, setOpen] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const toggle = useRef<HTMLButtonElement>(null)
  const own = ownTags(tags.index, kind, id)
  const suggestions = useMemo(() => suggestionsOf(tags, own), [tags, own])

  useEffect(() => {
    if (open) {
      input.current?.focus()
    }
  }, [open])

  useEffect(() => {
    if (request?.action === 'tags' && consume()) {
      setOpen(true)
      input.current?.focus()
    }
  }, [request])

  if (!tags.enabled) {
    return null
  }

  const add = async (tag: string) => {
    if (tag.trim() === '' || tags.pending) {
      return
    }
    if (await tags.add(kind, id, tag)) {
      setValue('')
      input.current?.focus()
    }
  }

  return (
    <section className={compact ? 'tag-editor compact' : 'tag-editor'} aria-label={t('ui.shell.tags.editor')}>
      {!compact && <div className="tag-editor-head">{t('ui.shell.tags.own')}</div>}
      {own.length > 0 ? <TagChips tags={own} onRemove={(tag) => void tags.remove(kind, id, tag.label)} /> : !compact && <span className="muted small">{t('ui.shell.tags.none')}</span>}
      {compact && <button ref={toggle} type="button" className="tag-editor-open" aria-label={t('ui.shell.tags.add')} aria-expanded={open} onClick={() => setOpen(!open)}>+</button>}
      {(!compact || open) && <form
        className="tag-editor-form"
        onKeyDown={(event) => {
          if (compact && event.key === 'Escape') {
            setOpen(false)
            toggle.current?.focus()
          }
        }}
        onSubmit={(event) => {
          event.preventDefault()
          void add(value)
        }}
      >
        <input ref={input} type="text" value={value} maxLength={40} aria-label={t('ui.shell.tags.placeholder')} placeholder={t('ui.shell.tags.placeholder')} onChange={(event) => setValue(event.target.value)} />
        <button type="submit" disabled={tags.pending || value.trim() === ''}>
          {t('ui.shell.tags.add')}
        </button>
      </form>}
      {(!compact || open) && suggestions.length > 0 && (
        <div className="tag-editor-suggestions">
          <span className="muted small">{t('ui.shell.tags.suggestions')}</span>
          {suggestions.map((tag) => (
            <button key={tag.token} type="button" className="tag-chip" disabled={tags.pending} onClick={() => void add(tag.label)}>
              {tag.label}
            </button>
          ))}
        </div>
      )}
      {tags.error && (
        <div className="note bad" role="status">
          {t(tags.error)}
        </div>
      )}
    </section>
  )
}

function suggestionsOf(tags: DayTags, own: TagChip[]): TagChip[] {
  const all = uniqueTags(tags.groups.map((group) => ({ token: `own:${group.tag.toLowerCase()}`, group: 'own' as const, label: group.tag })))
  return all.filter((tag) => !own.some((item) => sameTag(item.label, tag.label))).slice(0, 12)
}
