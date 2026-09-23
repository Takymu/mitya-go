/** Манифест предметной области: на каком языке говорить и что показывать.
 *
 *  Интерфейс один на все области. Слова («заявка» или «вызов»), цвета,
 *  поля карточек и форма события приходят с сервера — `/api/domains/{id}`,
 *  — а не зашиты в код. Добавить область теперь значит описать её в
 *  domain.yaml, не трогая интерфейс.
 */

import type { Job } from './types'

export interface Noun {
  nom: string
  gen: string
  dat: string
  acc: string
  nom_pl: string
  gen_pl: string
  dat_pl: string
  gender: 'm' | 'f' | 'n'
}

export interface FieldSpec {
  key: string
  title: string
  kind: 'text' | 'enum' | 'enum_list' | 'mode' | 'minutes' | 'time'
  enum: string | null
}

export interface EventForm {
  title: string
  fields: FieldSpec[]
  defaults: Record<string, unknown>
}

export interface DomainManifest {
  id: string
  title: string
  vocabulary: {
    job: Noun
    worker: Noun
    shift: Noun
    resources: Noun
    base: string
  }
  modes: Record<string, string>
  priority_classes: { code: string; title: string; asap: boolean }[]
  travel_model: string
  features: Record<string, boolean>
  ui: {
    color_by: string | null
    palette: Record<string, string>
    enums: Record<string, Record<string, string>>
    legend: { key: string; title: string; color: string }[]
    job_fields: FieldSpec[]
    worker_fields: FieldSpec[]
    event_forms: Record<string, EventForm>
    export_title: string | null
    metric_badge: { text: string; hint: string } | null
  }
}

/** Форма слова после числа: 1 заявка, 2 заявки, 5 заявок. */
export function counted(count: number, noun: Noun): string {
  const ten = count % 10
  const hundred = count % 100
  if (ten === 1 && hundred !== 11) return noun.nom
  if (ten >= 2 && ten <= 4 && !(hundred >= 12 && hundred <= 14)) return noun.gen
  return noun.gen_pl
}

/** «заявка» → «Заявка»: для заголовков таблиц. */
export function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Цвет задания: по тому полю, которое назвала предметная область. */
export function jobColor(manifest: DomainManifest | null, job: Job | undefined): string | null {
  if (!manifest || !job) return null
  const key = manifest.ui.color_by
  if (!key) return null
  const value = job[key]
  return typeof value === 'string' ? manifest.ui.palette[value] ?? null : null
}

/** Значение поля для показа: подписи перечислений и режимов — из манифеста. */
export function fieldText(
  manifest: DomainManifest | null,
  item: Record<string, unknown> | undefined,
  field: FieldSpec,
): string {
  if (!item) return ''
  const value = item[field.key]
  if (value === null || value === undefined || value === '') return ''
  const enums = manifest?.ui.enums ?? {}
  const title = (raw: unknown): string => {
    const text = String(raw)
    if (field.kind === 'mode') return manifest?.modes[text] ?? text
    if (field.enum) return enums[field.enum]?.[text] ?? text
    return text
  }
  if (field.kind === 'enum_list' && Array.isArray(value)) return value.map(title).join(', ')
  if (field.kind === 'minutes') return `${value} мин`
  return title(value)
}

/** Поля задания одной строкой: «Локальные работы · Работа с кабелем». */
export function jobSummary(manifest: DomainManifest | null, job: Job | undefined): string {
  if (!manifest || !job) return ''
  return manifest.ui.job_fields
    .map((field) => fieldText(manifest, job as Record<string, unknown>, field))
    .filter(Boolean)
    .join(' · ')
}
