import { useEffect, useState } from 'react'

import type { PlanVariant } from '../api'
import { DEFAULT_PARAMS, PlanParamsFields, type PlanParamsUi } from '../components/PlanControl'
import { useSettingsView } from '../data/hooks'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import type { Message, PluginStatus, SettingsSchema, SettingsView } from '../kernel/types'
import { useEditor, type PlanPreset } from '../shell/editor-context'
import { PluginBoundary, useSlotContext } from '../slots/Slot'
import { PLUGINS } from '../slots/registry'
import { pluginTitle } from './PluginsPage'
import { SchemaForm, type Choice } from './SchemaForm'
import { fieldsOf, problemsOf, submitted, valuesOf, type Values } from './schema-form'
import { Modal } from './SettingsDialog'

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

  return <PlanSettings folder={folderOf(dialogs.open.arg)} />
}

function PlanSettings({ folder }: { folder: string | null }) {
  const { days, dayId, params, setParams, plan, simTouched, busy, kernel, kernelDay, actions, dialogs } = useEditor()
  const t = useT()
  const view = useSettingsView()
  const saved = folder === null ? null : FOLDERS?.folderPreset(folder) ?? null
  const [draft, setDraft] = useState<PlanParamsUi>(saved?.params ?? params)
  const [edited, setEdited] = useState<VariantDraft | null>(folder === null ? lastVariant : null)
  const [continuing, setContinuing] = useState(false)
  const ready = kernel.state === 'on' && view.data !== null
  const variant = ready ? edited ?? variantFrom(view.data!, saved?.variant) : null
  const kernelSchema = view.data?.kernel_schema as unknown as SettingsSchema | undefined
  const problems = variant === null || kernelSchema === undefined ? {} : variantProblems(variant, kernelSchema, kernel.plugins)
  const invalid = Object.keys(problems).length > 0
  const brief = days.find((day) => day.id === dayId)

  useEffect(() => {
    if (continuing && params === draft) {
      dialogs.close()
      void actions.continueDay()
    }
  }, [continuing, params, draft, dialogs, actions])

  const preset = (): PlanPreset => ({
    params: draft,
    variant: variant === null || kernelSchema === undefined ? undefined : variantOf(variant, kernelSchema, kernel.plugins),
  })
  const runPlan = () => {
    lastVariant = variant
    setParams(draft)
    dialogs.close()
    void actions.planDay(preset())
  }
  const continueDay = () => {
    setParams(draft)
    setContinuing(true)
  }
  const reset = () => {
    setDraft(DEFAULT_PARAMS)
    setEdited(view.data === null ? null : variantFrom(view.data))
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
        {t('ui.settings.plan.run')}
      </button>
    </>
  )

  return (
    <Modal title={t('ui.settings.plan.title')} onClose={dialogs.close} className="st-plan" footer={footer}>
      <section className="st-group" aria-labelledby="st-plan-calc">
        <h3 id="st-plan-calc">{t('ui.settings.plan.calc')}</h3>
        <PlanParamsFields brief={brief} params={draft} onParams={setDraft} kernel={kernelDay} />
      </section>
      {variant !== null && kernelSchema !== undefined && (
        <VariantSections
          variant={variant}
          kernelSchema={kernelSchema}
          required={view.data?.required ?? []}
          statuses={kernel.plugins}
          problems={problems}
          onVariant={setEdited}
          t={t}
        />
      )}
    </Modal>
  )
}

interface VariantSectionsProps {
  variant: VariantDraft
  kernelSchema: SettingsSchema
  required: string[]
  statuses: PluginStatus[]
  problems: Record<string, Record<string, Message>>
  onVariant: (variant: VariantDraft) => void
  t: Translator
}

function VariantSections({ variant, kernelSchema, required, statuses, problems, onVariant, t }: VariantSectionsProps) {
  const setValues = (namespace: string, values: Values) => onVariant({ ...variant, settings: { ...variant.settings, [namespace]: values } })
  const engines: Choice[] = statuses
    .filter((status) => status.manifest.provides.includes(ENGINE) && variant.plugins.includes(status.manifest.id))
    .map((status) => ({ value: status.manifest.id, label: pluginTitle(t, status.manifest.id) }))

  return (
    <>
      <section className="st-group" aria-labelledby="st-plan-kernel">
        <h3 id="st-plan-kernel">{t('ui.settings.plan.kernel')}</h3>
        <SchemaForm
          namespace={KERNEL}
          schema={kernelSchema}
          values={variant.settings[KERNEL] ?? {}}
          problems={problems[KERNEL] ?? {}}
          onChange={(values) => setValues(KERNEL, values)}
          choices={{ [ENGINE]: engines }}
        />
      </section>
      {statuses.length > 0 && (
        <section className="st-group" aria-labelledby="st-plan-plugins">
          <h3 id="st-plan-plugins">{t('ui.settings.plan.plugins')}</h3>
          <ul className="st-toggles">
            {statuses.map((status) => {
              const id = status.manifest.id
              const locked = required.includes(id)
              const on = locked || variant.plugins.includes(id)
              return (
                <li key={id}>
                  <label className="check">
                    <input type="checkbox" checked={on} disabled={locked} onChange={(event) => onVariant(toggled(variant, id, event.target.checked))} />
                    {pluginTitle(t, id)}
                    {locked && <span className="st-locked">{t('ui.settings.plan.locked')}</span>}
                  </label>
                  {on && (
                    <PluginSettings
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
        </section>
      )}
    </>
  )
}

interface PluginSettingsProps {
  status: PluginStatus
  values: Values
  problems: Record<string, Message>
  onChange: (values: Values) => void
}

function PluginSettings({ status, values, problems, onChange }: PluginSettingsProps) {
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
      <SchemaForm namespace={id} schema={schema} values={valuesOf(schema, values)} problems={problems} onChange={onChange} />
    </div>
  )
}

export function toggled(variant: VariantDraft, id: string, on: boolean): VariantDraft {
  if (on) {
    return { ...variant, plugins: [...variant.plugins, id] }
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
