import { useT } from '../i18n/I18nProvider'
import { BUILTIN_PRESETS, setPresetSelection, usePresetSelection } from './plan-presets'
import { matchesSetting } from './search'

export function PresetsPage({ query = '' }: { query?: string }) {
  const t = useT()
  const selected = usePresetSelection()

  return (
    <div className="st-presets" role="group" aria-label={t('ui.settings.presets.title')}>
      {BUILTIN_PRESETS.map((id) => (
        <label key={id} className="check st-preset" hidden={!matchesSetting(query, t('ui.settings.presets.title'), t(`ui.settings.preset.${id}`))}>
          <input
            type="checkbox"
            checked={selected.includes(id)}
            disabled={selected.length === 1 && selected.includes(id)}
            onChange={(event) => setPresetSelection(event.target.checked ? [...selected, id] : selected.filter((item) => item !== id))}
          />
          {t(`ui.settings.preset.${id}`)}
        </label>
      ))}
    </div>
  )
}
