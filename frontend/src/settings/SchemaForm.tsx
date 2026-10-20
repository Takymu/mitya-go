import { useId } from 'react'

import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import type { Message, SettingsSchema } from '../kernel/types'
import { translatedOr } from './PluginsPage'
import { matchesSetting } from './search'
import { fieldsOf, optionOf, type Field, type Values } from './schema-form'

export interface Choice {
  value: string
  label: string
}

interface SchemaFormProps {
  namespace: string
  schema: SettingsSchema
  values: Values
  problems: Record<string, Message>
  onChange: (values: Values) => void
  query?: string
  choices?: Record<string, Choice[]>
}

interface FieldProps {
  field: Field
  value: unknown
  label: string
  choices: Choice[] | undefined
  describedBy: string | undefined
  invalid: boolean
  onValue: (value: unknown) => void
}

export function SchemaForm({ namespace, schema, values, problems, onChange, choices = {}, query = '' }: SchemaFormProps) {
  const t = useT()
  const id = useId()

  return (
    <div className="st-form">
      {matchingSchemaFields(t, namespace, schema, query).map((field) => {
        const problem = problems[field.name]
        const problemId = `${id}-${field.name}`
        const description = fieldDescription(t, namespace, field)
        const descriptionId = `${problemId}-description`
        const props: FieldProps = {
          field,
          value: values[field.name],
          label: fieldLabel(t, namespace, field),
          choices: choices[field.name] ?? (field.kind === 'enum' ? field.options.map((option) => ({ value: String(option), label: translatedOr(t, `${namespace}.settings.${field.name}.${option}`, String(option)) })) : undefined),
          describedBy: [problem ? problemId : '', description === '' ? '' : descriptionId].filter(Boolean).join(' ') || undefined,
          invalid: Boolean(problem),
          onValue: (value) => onChange({ ...values, [field.name]: value }),
        }
        return (
          <div key={field.name} className="st-field">
            <FieldInput {...props} />
            {description !== '' && <span id={descriptionId} className="st-description">{description}</span>}
            {problem && (
              <span id={problemId} className="st-error">
                {t(problem)}
              </span>
            )}
          </div>
        )
      })}
    </div>
  )
}

function FieldInput(props: FieldProps) {
  const { field } = props
  if (field.kind === 'boolean') {
    return <CheckField {...props} />
  }
  if (field.kind === 'integer' || field.kind === 'number') {
    return <NumberField {...props} />
  }
  if (field.kind === 'enum' || props.choices !== undefined) {
    return <ChoiceField {...props} />
  }
  if (field.kind === 'string') {
    return <TextField {...props} />
  }

  return (
    <div className="field">
      <span className="field-label">{props.label}</span>
      <output className="st-readonly">{JSON.stringify(props.value)}</output>
    </div>
  )
}

function CheckField({ value, label, describedBy, onValue }: FieldProps) {
  return (
    <label className="check">
      <input type="checkbox" checked={value === true} aria-describedby={describedBy} onChange={(event) => onValue(event.target.checked)} />
      {label}
    </label>
  )
}

function NumberField({ field, value, label, describedBy, invalid, onValue }: FieldProps) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      <input
        type="number"
        value={typeof value === 'number' ? value : ''}
        min={field.minimum}
        max={field.maximum}
        step={field.kind === 'integer' ? 1 : 'any'}
        aria-invalid={invalid}
        aria-describedby={describedBy}
        onChange={(event) => onValue(event.target.value === '' ? null : Number(event.target.value))}
      />
    </label>
  )
}

function ChoiceField({ field, value, label, choices, describedBy, onValue }: FieldProps) {
  const t = useT()
  const options = choices ?? field.options.map((option) => ({ value: String(option), label: String(option) }))

  return (
    <label className="field">
      <span className="field-label">{label}</span>
      <select aria-describedby={describedBy} value={value === null || value === undefined ? '' : String(value)} onChange={(event) => onValue(event.target.value === '' ? null : optionOf(field, event.target.value))}>
        {field.nullable && <option value="">{t('ui.settings.form.none')}</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  )
}

function TextField({ field, value, label, describedBy, onValue }: FieldProps) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      <input
        type="text"
        aria-describedby={describedBy}
        value={typeof value === 'string' ? value : ''}
        onChange={(event) => onValue(event.target.value === '' && field.nullable ? null : event.target.value)}
      />
    </label>
  )
}

export function fieldLabel(t: Translator, namespace: string, field: Field): string {
  const own = translatedOr(t, `ui.settings.${namespace}.${field.name}`, '')
  if (own !== '') {
    return own
  }

  return translatedOr(t, `${namespace}.settings.${field.name}`, field.title)
}

export function fieldDescription(t: Translator, namespace: string, field: Field): string {
  const own = translatedOr(t, `ui.settings.${namespace}.${field.name}.description`, '')
  if (own !== '') {
    return own
  }

  return translatedOr(t, `${namespace}.settings.${field.name}.description`, field.description)
}

export function matchingSchemaFields(t: Translator, namespace: string, schema: SettingsSchema, query: string): Field[] {
  return fieldsOf(schema).filter((field) => matchesSetting(query, fieldLabel(t, namespace, field), fieldDescription(t, namespace, field)))
}
