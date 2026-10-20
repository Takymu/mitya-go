import { useT } from '../i18n/I18nProvider'
import { TagToggle } from './TagChips'
import { groupedTags, toggledTag, type TagChip } from './tags-filter'

interface TagBarProps {
  tags: TagChip[]
  selected: string[]
  onChange: (tags: string[]) => void
}

export function TagBar({ tags, selected, onChange }: TagBarProps) {
  const t = useT()
  const groups = groupedTags(tags)
  if (groups.length === 0) {
    return null
  }
  return (
    <div className="ls-tags" role="group" aria-label={t('ui.shell.tags.filter')}>
      <span className="ls-tags-title">{t('ui.shell.tags.filter')}</span>
      <div className="ls-tags-list">
        {groups.map(([group, items]) => (
          <div key={group} className="ls-tag-group" role="group" aria-label={t(`ui.shell.tags.group.${group}`)}>
            <span className="ls-tag-group-title">{t(`ui.shell.tags.group.${group}`)}</span>
            {items.map((tag) => (
              <TagToggle key={tag.token} tag={tag} selected={selected.includes(tag.token)} onToggle={() => onChange(toggledTag(selected, tag.token))} />
            ))}
          </div>
        ))}
      </div>
      {selected.length > 0 && (
        <button type="button" className="ls-tags-clear" onClick={() => onChange([])}>
          {t('ui.shell.tags.clear')}
        </button>
      )}
    </div>
  )
}
