import { describe, expect, it } from 'vitest'
import settingsView from '../src/kernel/fixtures/settings-view.json'
import type { PluginStatus, SettingsSchema } from '../src/kernel/types'
import { fieldsOf, optionOf, problemsOf, submitted, valuesOf } from '../src/settings/schema-form'
import pluginsFixture from './fixtures/kernel/plugins.json'

const statuses = pluginsFixture as unknown as PluginStatus[]
const schemaOf = (id: string) => statuses.find((status) => status.manifest.id === id)!.manifest.settings as unknown as SettingsSchema
const lunch = schemaOf('lunch-break')
const geocoder = schemaOf('geocoder-dadata')
const kernel = settingsView.kernel_schema as unknown as SettingsSchema

describe('fieldsOf', () => {
  it('reads every supported property type of a plugin schema', () => {
    const kinds = Object.fromEntries(fieldsOf(lunch).map((field) => [field.name, field.kind]))

    expect(kinds).toEqual({
      duration_min: 'integer',
      earliest: 'integer',
      mode: 'enum',
      strictness: 'enum',
      max_shift_min: 'integer',
      paid: 'boolean',
      share: 'number',
    })
  })

  it('takes enum options inline and through $ref to $defs', () => {
    const fields = fieldsOf(lunch)

    expect(fields.find((field) => field.name === 'mode')?.options).toEqual(['fixed', 'flexible'])
    expect(fields.find((field) => field.name === 'strictness')?.options).toEqual(['soft', 'hard'])
  })

  it('reads anyOf with null as a nullable field', () => {
    const shift = fieldsOf(lunch).find((field) => field.name === 'max_shift_min')
    const engine = fieldsOf(kernel).find((field) => field.name === 'engine')

    expect(shift).toMatchObject({ kind: 'integer', nullable: true, default: null })
    expect(engine).toMatchObject({ kind: 'string', nullable: true, default: null })
  })

  it('hides deployer keys', () => {
    expect(fieldsOf(geocoder).map((field) => field.name)).toEqual(['timeout_s'])
    expect(fieldsOf(kernel).map((field) => field.name)).toEqual(['engine', 'from_scratch', 'time_limit_s', 'no_improve_s', 'seed'])
  })

  it('shows an unfamiliar type as read only', () => {
    const schema: SettingsSchema = {
      type: 'object',
      additionalProperties: false,
      properties: { zones: { type: 'array', default: ['north'] }, raw: { default: 3 } },
    }

    expect(fieldsOf(schema).map((field) => field.kind)).toEqual(['unknown', 'unknown'])
    expect(submitted(schema, valuesOf(schema))).toEqual({})
  })

  it('reads a malformed manifest schema as no fields', () => {
    const empty = {} as SettingsSchema
    const broken = { properties: { bad: null, odd: 'text' } } as unknown as SettingsSchema

    expect(fieldsOf(empty)).toEqual([])
    expect(fieldsOf(undefined as unknown as SettingsSchema)).toEqual([])
    expect(fieldsOf(broken)).toEqual([])
    expect(problemsOf(empty, valuesOf(empty))).toEqual({})
  })
})

describe('optionOf', () => {
  it('keeps the type of the picked enum option', () => {
    const schema: SettingsSchema = {
      type: 'object',
      additionalProperties: false,
      properties: { level: { enum: [1, 2, 3], default: 1 }, strict: { enum: [true, false], default: true } },
    }
    const [level, strict] = fieldsOf(schema)

    expect(optionOf(level, '2')).toBe(2)
    expect(optionOf(strict, 'false')).toBe(false)
    expect(optionOf(fieldsOf(lunch).find((field) => field.name === 'mode')!, 'fixed')).toBe('fixed')
  })

  it('keeps a value outside the options as text', () => {
    const engine = fieldsOf(kernel).find((field) => field.name === 'engine')!

    expect(optionOf(engine, 'engine-ortools')).toBe('engine-ortools')
  })
})

describe('valuesOf and submitted', () => {
  it('submit the defaults when nothing is changed', () => {
    expect(submitted(lunch, valuesOf(lunch))).toEqual({
      duration_min: 30,
      earliest: 660,
      mode: 'flexible',
      strictness: 'soft',
      max_shift_min: null,
      paid: false,
      share: 0.5,
    })
    expect(submitted(kernel, valuesOf(kernel))).toEqual({
      engine: null,
      from_scratch: false,
      time_limit_s: 20,
      no_improve_s: 6,
      seed: 42,
    })
  })

  it('start from saved values over the defaults', () => {
    const values = valuesOf(kernel, { time_limit_s: 45, engine: 'engine-ortools' })

    expect(submitted(kernel, values)).toMatchObject({ time_limit_s: 45, engine: 'engine-ortools', seed: 42 })
  })

  it('never send deployer keys or keys outside the schema', () => {
    const values = valuesOf(geocoder, { api_key: 'secret', timeout_s: 9, extra: 1 })

    expect(submitted(geocoder, values)).toEqual({ timeout_s: 9 })
    expect(submitted(kernel, { ...valuesOf(kernel), tiers: ['main', 'late'] })).not.toHaveProperty('tiers')
  })
})

describe('problemsOf', () => {
  it('passes the defaults', () => {
    expect(problemsOf(lunch, valuesOf(lunch))).toEqual({})
    expect(problemsOf(kernel, valuesOf(kernel))).toEqual({})
  })

  it('checks minimum, maximum and the exclusive bounds', () => {
    const values = { ...valuesOf(lunch), duration_min: 121, earliest: 1440, share: 0 }

    expect(problemsOf(lunch, values)).toEqual({
      duration_min: { key: 'ui.settings.form.maximum', params: { max: 120 } },
      earliest: { key: 'ui.settings.form.below', params: { max: 1440 } },
      share: { key: 'ui.settings.form.above', params: { min: 0 } },
    })
    expect(problemsOf(kernel, { ...valuesOf(kernel), seed: -1 })).toEqual({
      seed: { key: 'ui.settings.form.minimum', params: { min: 0 } },
    })
  })

  it('wants whole numbers for integers and a value unless null is allowed', () => {
    const values = { ...valuesOf(lunch), duration_min: 1.5, share: null, max_shift_min: null }

    expect(problemsOf(lunch, values)).toEqual({
      duration_min: { key: 'ui.settings.form.integer', params: {} },
      share: { key: 'ui.settings.form.required', params: {} },
    })
  })
})
