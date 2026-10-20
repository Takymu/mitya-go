import type { JsonSchema, Message, SettingsSchema } from '../kernel/types'

export type FieldKind = 'integer' | 'number' | 'boolean' | 'string' | 'enum' | 'unknown'

export type Values = Record<string, unknown>

export interface Field {
  name: string
  title: string
  description: string
  kind: FieldKind
  options: unknown[]
  nullable: boolean
  default: unknown
  minimum?: number
  maximum?: number
  exclusiveMinimum?: number
  exclusiveMaximum?: number
}

const PLAIN_KINDS: readonly FieldKind[] = ['integer', 'number', 'boolean', 'string']
const REF_PREFIX = '#/$defs/'

export function fieldsOf(schema: SettingsSchema): Field[] {
  const fields: Field[] = []
  for (const [name, property] of Object.entries(schema?.properties ?? {})) {
    if (typeof property !== 'object' || property === null || property['x-layer'] === 'deployer') {
      continue
    }
    fields.push(fieldOf(schema, name, property))
  }

  return fields
}

export function valuesOf(schema: SettingsSchema, saved: Values = {}): Values {
  const values: Values = {}
  for (const field of fieldsOf(schema)) {
    values[field.name] = Object.hasOwn(saved, field.name) ? saved[field.name] : field.default
  }

  return values
}

export function submitted(schema: SettingsSchema, values: Values): Values {
  const sent: Values = {}
  for (const field of fieldsOf(schema)) {
    if (field.kind === 'unknown') {
      continue
    }
    sent[field.name] = values[field.name] ?? null
  }

  return sent
}

export function optionOf(field: Field, text: string): unknown {
  return field.options.find((option) => String(option) === text) ?? text
}

export function problemsOf(schema: SettingsSchema, values: Values): Record<string, Message> {
  const problems: Record<string, Message> = {}
  for (const field of fieldsOf(schema)) {
    const problem = problemOf(field, values[field.name])
    if (problem !== null) {
      problems[field.name] = problem
    }
  }

  return problems
}

function fieldOf(schema: SettingsSchema, name: string, property: JsonSchema): Field {
  const branches = property.anyOf ?? [property]
  const nullable = branches.some((branch) => branch.type === 'null')
  const value = resolved(schema, branches.find((branch) => branch.type !== 'null') ?? {})
  const merged = { ...value, ...property }

  return {
    name,
    title: merged.title ?? name,
    description: merged.description ?? '',
    kind: kindOf(value),
    options: value.enum ?? [],
    nullable,
    default: property.default ?? null,
    minimum: merged.minimum,
    maximum: merged.maximum,
    exclusiveMinimum: merged.exclusiveMinimum,
    exclusiveMaximum: merged.exclusiveMaximum,
  }
}

function resolved(schema: SettingsSchema, property: JsonSchema): JsonSchema {
  if (property.$ref === undefined || !property.$ref.startsWith(REF_PREFIX)) {
    return property
  }

  return { ...schema.$defs?.[property.$ref.slice(REF_PREFIX.length)], ...property }
}

function kindOf(property: JsonSchema): FieldKind {
  if (property.enum !== undefined) {
    return 'enum'
  }
  if (property.$ref !== undefined) {
    return 'unknown'
  }

  return PLAIN_KINDS.find((kind) => kind === property.type) ?? 'unknown'
}

function problemOf(field: Field, value: unknown): Message | null {
  if (field.kind !== 'integer' && field.kind !== 'number') {
    return null
  }
  if (value === null || value === undefined) {
    return field.nullable ? null : message('required')
  }
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return message('required')
  }

  return boundProblem(field, value)
}

function boundProblem(field: Field, value: number): Message | null {
  if (field.kind === 'integer' && !Number.isInteger(value)) {
    return message('integer')
  }
  if (field.minimum !== undefined && value < field.minimum) {
    return message('minimum', { min: field.minimum })
  }
  if (field.exclusiveMinimum !== undefined && value <= field.exclusiveMinimum) {
    return message('above', { min: field.exclusiveMinimum })
  }
  if (field.maximum !== undefined && value > field.maximum) {
    return message('maximum', { max: field.maximum })
  }
  if (field.exclusiveMaximum !== undefined && value >= field.exclusiveMaximum) {
    return message('below', { max: field.exclusiveMaximum })
  }

  return null
}

function message(name: string, params: Message['params'] = {}): Message {
  return { key: `ui.settings.form.${name}`, params }
}
