import { DEFAULT_PARAMS, type PlanParamsUi } from '../components/PlanControl'
import type { Translator } from '../i18n/i18n'
import type { PlanPreset } from '../shell/editor-context'
import { storedValue } from '../tree/stored-value'

export const BUILTIN_PRESETS = ['min_engineers', 'min_distance', 'balanced', 'rating_priority'] as const
export type BuiltinPreset = typeof BUILTIN_PRESETS[number]
export const PRESETS_STORAGE = 'planning-presets-v1'

const stored = storedValue(PRESETS_STORAGE, parsePresetSelection)

export function parsePresetSelection(raw: unknown): BuiltinPreset[] {
  if (!Array.isArray(raw)) {
    return [...BUILTIN_PRESETS]
  }
  const selected = BUILTIN_PRESETS.filter((id) => raw.includes(id))
  return selected.length === 0 ? [...BUILTIN_PRESETS] : selected
}

export function usePresetSelection(): BuiltinPreset[] {
  return stored.use()
}

export function setPresetSelection(selected: BuiltinPreset[]): void {
  stored.write(parsePresetSelection(selected))
}

export function selectedPlanPresets(t: Translator, saved?: PlanPreset | null, params: PlanParamsUi = DEFAULT_PARAMS): PlanPreset {
  const base = saved ?? { params }
  return {
    ...base,
    variants: stored.read().map((objective) => ({
      name: t(`ui.settings.preset.${objective}`),
      params: { ...base.params, objective },
      variant: base.variant,
    })),
  }
}
