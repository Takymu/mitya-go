import { useEffect, useState } from 'react'

import type { PlanVariant } from '../api'
import { DEFAULT_PARAMS, matchingPlanParams, PlanParamsFields, type PlanParamsUi } from '../components/PlanControl'
import { useSettingsView } from '../data/hooks'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import type { Message, PluginStatus, SettingsSchema, SettingsView } from '../kernel/types'
import { useEditor, type PlanPreset } from '../shell/editor-context'
import { PluginBoundary, useSlotContext } from '../slots/Slot'
import { PLUGINS } from '../slots/registry'
import { pluginTitle, translatedOr } from './PluginsPage'
import { PresetsPage } from './PresetsPage'
import { BUILTIN_PRESETS, selectedPlanPresets } from './plan-presets'
import { matchingSchemaFields, SchemaForm, type Choice } from './SchemaForm'
import { fieldsOf, problemsOf, submitted, valuesOf, type Values } from './schema-form'
import { Modal } from './SettingsDialog'
import { SettingsGroup } from './SettingsGroup'
import { matchesSetting } from './search'

interface FolderPresets {
  folderPreset: (folderId: string) => PlanPreset | null
  setFolderPreset: (folderId: string, preset: PlanPreset | null) => void
}

interface VariantDraft {
  plugins: string[]
  settings: Record<string, Values>
}

const KERNEL = 'kernel'
const ENGINE = 'engine'
const FOLDERS: FolderPresets | null =
  Object.values(import.meta.glob<FolderPresets>('../tree/folders.ts', { eager: true }))[0] ?? null

let lastVariant: VariantDraft | null = null

export function PlanSettingsDialog() {
  const { dialogs } = useEditor()
  if (dialogs.open?.name !== 'plan-settings') {
    return null
  }

  const oneOff = (dialogs.open.arg as { oneOff?: boolean } | undefined)?.oneOff === true
  return <PlanSettings folder={folderOf(dialogs.open.arg)} oneOff={oneOff} />
}

function PlanSettings({ folder, oneOff }: { folder: string | null; oneOff: boolean }) {
  const { days, dayId, params, setParams, plan, simTouched, busy, kernel, kernelDay, actions, dialogs } = useEditor()
  const t = useT()
  const view = useSettingsView()
  const saved = folder === null ? null : FOLDERS?.folderPreset(folder) ?? null
  const initial = saved?.params ?? params
  const single = oneOff || !kernelDay
  const objective = initial.objective === 'auto' ? 'min_engineers' : initial.objective
  const [draft, setDraft] = useState<PlanParamsUi>({ ...initial, objective: single ? objective : 'auto' })
  const [edited, setEdited] = useState<VariantDraft | null>(folder === null && lastVariant !== null ? variantWithParams(lastVariant, initial) : null)
  const [continuing, setContinuing] = useState(false)
  const [search, setSearch] = useState('')
  const query = search.trim()
  const ready = kernelDay && kernel.state === 'on' && view.data !== null
  const variant = ready ? edited ?? variantWithParams(variantFrom(view.data!, saved?.variant), draft) : null
  const kernelSchema = view.data?.kernel_schema as unknown as SettingsSchema | undefined
  const problems = variant === null || kernelSchema === undefined ? {} : variantProblems(variant, kernelSchema, kernel.plugins)
  const invalid = Object.keys(problems).length > 0
  const brief = days.find((day) => day.id === dayId)
  const calculationMatches = matchingPlanParams(t, query, kernelDay).some((field) => single || field !== 'objective')
  const presetsMatch = !single && (matchesSetting(query, t('ui.settings.presets.title')) ||
    BUILTIN_PRESETS.some((id) => matchesSetting(query, t(`ui.settings.preset.${id}`))))
  const variantMatches = variant !== null && kernelSchema !== undefined && (
    matchingSchemaFields(t, KERNEL, kernelSchema, query).length > 0 || matchingPlugins(t, kernel.plugins, query).length > 0
  )

  useEffect(() => {
    if (continuing && params === draft) {
      dialogs.close()
      void actions.continueDay()
    }
  }, [continuing, params, draft, dialogs, actions])

  const editParams = (next: PlanParamsUi) => {
    setDraft(next)
    if (variant !== null) {
      setEdited(variantWithParams(variant, next))
    }
  }

  const editVariant = (next: VariantDraft) => {
    setEdited(next)
    setDraft({
      ...draft,
      timeLimit: Number(next.settings[KERNEL]?.time_limit_s ?? draft.timeLimit),
      lunch: next.plugins.includes('lunch-break'),
      variableDuration: next.plugins.includes('duration-variable'),
    })
  }

  const preset = (): PlanPreset => ({
    params: { ...draft, objective: draft.objective === 'auto' ? 'min_engineers' : draft.objective },
    variant: variant === null || kernelSchema === undefined ? undefined : variantOf(variant, kernelSchema, kernel.plugins),
  })
  const runPlan = () => {
    const configured = preset()
    lastVariant = variant
    setParams(draft)
    dialogs.close()
    void actions.planDay(kernelDay ? (oneOff ? { ...configured, variants: [{ ...configured, name: '' }] } : selectedPlanPresets(t, configured)) : configured)
  }
  const continueDay = () => {
    setParams(draft)
    setContinuing(true)
  }
  const reset = () => {
    setDraft({ ...DEFAULT_PARAMS, objective: single ? 'min_engineers' : 'auto' })
    setEdited(view.data === null ? null : variantWithParams(variantFrom(view.data), DEFAULT_PARAMS))
  }

  const footer = (
    <>
      <button type="button" className="link" onClick={reset}>
        {t('ui.settings.plan.reset')}
      </button>
      {folder !== null && FOLDERS !== null && (
        <button type="button" disabled={invalid} onClick={() => FOLDERS.setFolderPreset(folder, preset())}>
          {t('ui.settings.plan.save-preset')}
        </button>
      )}
      {invalid && (
        <span className="st-error" role="status">
          {t('ui.settings.plan.invalid')}
        </span>
      )}
      {plan && simTouched && (
        <button type="button" disabled={busy || continuing} onClick={continueDay}>
          {t('ui.settings.plan.continue')}
        </button>
      )}
      <button type="button" className="primary" disabled={busy || invalid || brief === undefined} onClick={runPlan}>
        {t(single ? 'ui.settings.plan.run' : 'ui.settings.plan.run-presets')}
      </button>
    </>
  )

  return (
    <Modal title={t(single ? 'ui.settings.plan.title' : 'ui.settings.plan.presets-title')} onClose={dialogs.close} className="st-plan" footer={footer}>
      <div className="st-search">
        <label className="st-search-label" htmlFor="st-plan-search">{t('ui.settings.plan.search')}</label>
        <input
          id="st-plan-search"
          type="search"
          name="plan-settings-search"
          autoComplete="off"
          placeholder={t('ui.settings.plan.search-placeholder')}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>
      <div className="st-plan-groups">
        {!single && <SettingsGroup id="st-plan-presets" title={t('ui.settings.presets.title')} query={query} hidden={!presetsMatch}>
          <PresetsPage query={query} />
        </SettingsGroup>}
        <SettingsGroup id="st-plan-calc" title={t('ui.settings.plan.calc')} query={query} hidden={!calculationMatches}>
          <PlanParamsFields brief={brief} params={draft} onParams={editParams} kernel={kernelDay} query={query} objectives={single ? BUILTIN_PRESETS : []} />
        </SettingsGroup>
        {variant !== null && kernelSchema !== undefined && (
          <VariantSections
            query={query}
            variant={variant}
            kernelSchema={kernelSchema}
            required={view.data?.required ?? []}
            statuses={kernel.plugins}
            problems={problems}
            onVariant={editVariant}
            t={t}
          />
        )}
        {!presetsMatch && !calculationMatches && !variantMatches && <p className="st-empty" role="status">{t('ui.settings.plan.no-results')}</p>}
      </div>
    </Modal>
  )
}

interface VariantSectionsProps {
  query: string
  variant: VariantDraft
  kernelSchema: SettingsSchema
  required: string[]
  statuses: PluginStatus[]
  problems: Record<string, Record<string, Message>>
  onVariant: (variant: VariantDraft) => void
  t: Translator
}

function VariantSections({ query, variant, kernelSchema, required, statuses, problems, onVariant, t }: VariantSectionsProps) {
  const setValues = (namespace: string, values: Values) => onVariant({ ...variant, settings: { ...variant.settings, [namespace]: values } })
  const engines: Choice[] = statuses
    .filter((status) => status.manifest.provides.includes(ENGINE) && variant.plugins.includes(status.manifest.id))
    .map((status) => ({ value: status.manifest.id, label: pluginTitle(t, status.manifest.id) }))

  return (
    <>
      <SettingsGroup id="st-plan-kernel" title={t('ui.settings.plan.kernel')} query={query} hidden={matchingSchemaFields(t, KERNEL, kernelSchema, query).length === 0} initiallyClosed>
        <SchemaForm
          query={query}
          namespace={KERNEL}
          schema={kernelSchema}
          values={variant.settings[KERNEL] ?? {}}
          problems={problems[KERNEL] ?? {}}
          onChange={(values) => setValues(KERNEL, values)}
          choices={{ [ENGINE]: engines }}
        />
      </SettingsGroup>
      {statuses.length > 0 && (
        <SettingsGroup id="st-plan-plugins" title={t('ui.settings.plan.plugins')} query={query} hidden={matchingPlugins(t, statuses, query).length === 0} initiallyClosed>
          <ul className="st-toggles">
            {statuses.map((status) => {
              const id = status.manifest.id
              const locked = required.includes(id)
              const on = locked || variant.plugins.includes(id)
              return (
                <li key={id} hidden={matchingPlugins(t, [status], query).length === 0}>
                  <label className="check">
                    <input type="checkbox" checked={on} disabled={locked} onChange={(event) => onVariant(toggled(variant, id, event.target.checked))} />
                    {pluginTitle(t, id)}
                    {locked && <span className="st-locked">{t('ui.settings.plan.locked')}</span>}
                  </label>
                  {translatedOr(t, `${id}.description`, '') !== '' && <p className="st-description">{translatedOr(t, `${id}.description`, '')}</p>}
                  {on && (
                    <PluginSettings
                      query={query}
                      status={status}
                      values={variant.settings[id] ?? {}}
                      problems={problems[id] ?? {}}
                      onChange={(values) => setValues(id, values)}
                    />
                  )}
                </li>
              )
            })}
          </ul>
        </SettingsGroup>
      )}
    </>
  )
}

interface PluginSettingsProps {
  query: string
  status: PluginStatus
  values: Values
  problems: Record<string, Message>
  onChange: (values: Values) => void
}

function PluginSettings({ query, status, values, problems, onChange }: PluginSettingsProps) {
  const { props } = useSlotContext()
  const id = status.manifest.id
  const Contribution = PLUGINS.find((plugin) => plugin.id === id)?.slots?.settings
  const schema = schemaOf(status)
  if (Contribution !== undefined) {
    return (
      <PluginBoundary pluginId={id}>
        <Contribution {...props} />
      </PluginBoundary>
    )
  }
  if (fieldsOf(schema).length === 0) {
    return null
  }

  return (
    <div className="st-plugin-form">
      <SchemaForm query={query} namespace={id} schema={schema} values={valuesOf(schema, values)} problems={problems} onChange={onChange} />
    </div>
  )
}

export function toggled(variant: VariantDraft, id: string, on: boolean): VariantDraft {
  if (on) {
    return variant.plugins.includes(id) ? variant : { ...variant, plugins: [...variant.plugins, id] }
  }
  const plugins = variant.plugins.filter((plugin) => plugin !== id)
  const kernel = variant.settings[KERNEL]
  if (kernel?.[ENGINE] !== id) {
    return { ...variant, plugins }
  }

  return { plugins, settings: { ...variant.settings, [KERNEL]: { ...kernel, [ENGINE]: null } } }
}

function folderOf(arg: unknown): string | null {
  const folder = (arg as { folder?: unknown } | null | undefined)?.folder
  return typeof folder === 'string' ? folder : null
}

function schemaOf(status: PluginStatus): SettingsSchema {
  return status.manifest.settings as unknown as SettingsSchema
}

function variantWithParams(variant: VariantDraft, params: PlanParamsUi): VariantDraft {
  const next = toggled(toggled(variant, 'lunch-break', params.lunch), 'duration-variable', params.variableDuration)
  return { ...next, settings: { ...next.settings, [KERNEL]: { ...next.settings[KERNEL], time_limit_s: params.timeLimit } } }
}

function variantFrom(view: SettingsView, saved?: PlanVariant): VariantDraft {
  const base = saved ?? view.params
  const settings: Record<string, Values> = {}
  for (const [namespace, values] of Object.entries(base.settings)) {
    settings[namespace] = { ...values }
  }
  settings[KERNEL] = valuesOf(view.kernel_schema as unknown as SettingsSchema, base.settings[KERNEL])

  return { plugins: [...new Set([...base.plugins, ...view.required])], settings }
}

function enabledStatuses(variant: VariantDraft, statuses: PluginStatus[]): PluginStatus[] {
  return statuses.filter((status) => variant.plugins.includes(status.manifest.id))
}

function variantProblems(variant: VariantDraft, kernelSchema: SettingsSchema, statuses: PluginStatus[]): Record<string, Record<string, Message>> {
  const problems: Record<string, Record<string, Message>> = {}
  const checks: [string, SettingsSchema][] = [[KERNEL, kernelSchema]]
  for (const status of enabledStatuses(variant, statuses)) {
    checks.push([status.manifest.id, schemaOf(status)])
  }

  for (const [namespace, schema] of checks) {
    const found = problemsOf(schema, valuesOf(schema, variant.settings[namespace]))
    if (Object.keys(found).length > 0) {
      problems[namespace] = found
    }
  }

  return problems
}

function variantOf(variant: VariantDraft, kernelSchema: SettingsSchema, statuses: PluginStatus[]): PlanVariant {
  const settings: PlanVariant['settings'] = { [KERNEL]: submitted(kernelSchema, variant.settings[KERNEL] ?? {}) }
  for (const status of enabledStatuses(variant, statuses)) {
    const schema = schemaOf(status)
    if (fieldsOf(schema).length > 0) {
      settings[status.manifest.id] = submitted(schema, valuesOf(schema, variant.settings[status.manifest.id]))
    }
  }

  return { plugins: variant.plugins, settings }
}

function matchingPlugins(t: Translator, statuses: PluginStatus[], query: string): PluginStatus[] {
  return statuses.filter((status) => matchesSetting(query, pluginTitle(t, status.manifest.id), translatedOr(t, `${status.manifest.id}.description`, '')) ||
    matchingSchemaFields(t, status.manifest.id, schemaOf(status), query).length > 0,
  )
}
