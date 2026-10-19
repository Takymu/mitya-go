import type { Message, Violation } from './types.gen'

export type * from './types.gen'

export interface JsonSchema {
  type?: 'integer' | 'number' | 'boolean' | 'string' | 'array' | 'object' | 'null'
  title?: string
  description?: string
  default?: unknown
  enum?: unknown[]
  $ref?: string
  anyOf?: JsonSchema[]
  minimum?: number
  maximum?: number
  exclusiveMinimum?: number
  exclusiveMaximum?: number
  'x-layer'?: 'deployer'
}

export interface SettingsSchema {
  type: 'object'
  title?: string
  properties: Record<string, JsonSchema>
  additionalProperties: boolean
  $defs?: Record<string, JsonSchema>
}

export type Dictionaries = Record<string, Record<string, string>>

export interface Rejected {
  reasons: Message[]
  violations: Violation[]
}
