import { useMemo, useRef, useState } from 'react'

import { useT } from '../i18n/I18nProvider'
import { TagChips } from '../lists/TagChips'
import { ownTags, sameTag, uniqueTags, type TagChip } from '../lists/tags-filter'
import { NO_DAY_TAGS, type DayTags } from '../lists/use-day-tags'
import { useEditor } from '../shell/editor-context'

export function TagEditor({ kind, id }: { kind: 'order' | 'engineer'; id: string }) {
  const { tags: found } = useEditor()
  const tags = found ?? NO_DAY_TAGS
  const t = useT()
  const [value, setValue] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const own = ownTags(tags.index, kind, id)
  const suggestions = useMemo(() => suggestionsOf(tags, own), [tags, own])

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
    <section className="tag-editor" aria-label={t('ui.shell.tags.editor')}>
      <div className="tag-editor-head">{t('ui.shell.tags.own')}</div>
      {own.length > 0 ? <TagChips tags={own} onRemove={(tag) => void tags.remove(kind, id, tag.label)} /> : <span className="muted small">{t('ui.shell.tags.none')}</span>}
      <form
        className="tag-editor-form"
        onSubmit={(event) => {
          event.preventDefault()
          void add(value)
        }}
      >
        <input ref={input} type="text" value={value} maxLength={40} aria-label={t('ui.shell.tags.placeholder')} placeholder={t('ui.shell.tags.placeholder')} onChange={(event) => setValue(event.target.value)} />
        <button type="submit" disabled={tags.pending || value.trim() === ''}>
          {t('ui.shell.tags.add')}
        </button>
      </form>
      {suggestions.length > 0 && (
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
