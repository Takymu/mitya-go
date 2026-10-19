export type Param = string | number | boolean | string[]

export interface Message {
  key: string
  params: Record<string, Param>
}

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

export interface Limits {
  routes: number | null
  orders: number | null
  nodes: number | null
  kinds: number | null
  zones: number | null
  total: number | null
  price: number | null
  prices: Record<string, number>
}

export interface Supports {
  features: string[]
  limits: Limits
}

export interface Manifest {
  id: string
  version: string
  contract: string
  provides: string[]
  requires: string[]
  optional: string[]
  uses: string[]
  supports: Supports | null
  settings: SettingsSchema
  fields: Record<string, Record<string, JsonSchema>>
  i18n: string
  frontend: boolean
}

export interface PluginStatus {
  manifest: Manifest
  enabled: boolean
  reasons: Message[]
  providers: Record<string, string>
}

export type Dictionaries = Record<string, Record<string, string>>

export interface Actor {
  kind: string
  id: string
  subject: string | null
}

export interface Operation {
  id: string
  kind: string
  actor: Actor
  state: 'running' | 'done' | 'failed' | 'cancelled'
  progress: number | null
  message: Message | null
  result: string | null
}

export interface Selection {
  orders: string[]
  engineers: string[]
}

export interface UrlState {
  day: string | null
  plan: string | null
  selection: Selection
  at: number | null
  page: string | null
}

export interface Notification {
  id: string
  at: string
  message: Message
  link: UrlState | null
}

export interface CommandCall {
  name: string
  args?: Record<string, unknown>
  day_id?: string | null
  plan_id?: string | null
  expected_version?: number | null
  at?: number | null
  request_id: string
}

export interface Committed {
  seq: number
  plan_id: string | null
  version: number | null
  result: Record<string, unknown>
}

export interface Conflict {
  plan_id: string
  expected: number
  actual: number
  reason: Message
}

export interface Violation {
  message: Message
  order_id: string | null
  engineer_id: string | null
}

export interface Rejected {
  reasons: Message[]
  violations: Violation[]
}
