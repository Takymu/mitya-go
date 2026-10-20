import type { EngineerFilter } from '../engineer-filter'
import { tr } from '../i18n/i18n'
import { SKILL_RU, TRANSPORT_RU } from '../labels'
import type { Engineer, Order, Plan } from '../types'

export type TagGroupId = 'skill' | 'transport' | 'district' | 'work' | 'priority' | 'status' | 'own'

export interface TagChip {
  token: string
  group: TagGroupId
  label: string
}

export interface TagTarget {
  target_kind: 'order' | 'engineer'
  target_id: string
}

export interface DayTag {
  tag: string
  targets: TagTarget[]
}

export interface TagIndex {
  order: Record<string, string[]>
  engineer: Record<string, string[]>
}

export const TAG_GROUPS: TagGroupId[] = ['skill', 'transport', 'district', 'work', 'priority', 'status', 'own']

export const EMPTY_TAG_INDEX: TagIndex = { order: Object.create(null), engineer: Object.create(null) }

export function tagToken(group: TagGroupId, value: string): string {
  return `${group}:${value.trim().toLowerCase()}`
}

export function tagIndex(groups: DayTag[]): TagIndex {
  const index: TagIndex = { order: Object.create(null), engineer: Object.create(null) }
  for (const group of groups) {
    for (const target of group.targets) {
      const tags = index[target.target_kind][target.target_id] ?? []
      if (!tags.some((tag) => sameTag(tag, group.tag))) {
        tags.push(group.tag)
      }
      index[target.target_kind][target.target_id] = tags
    }
  }
  return index
}

export function sameTag(left: string, right: string): boolean {
  return left.trim().toLowerCase() === right.trim().toLowerCase()
}

export function ownTags(index: TagIndex, kind: 'order' | 'engineer', id: string): TagChip[] {
  return (index[kind][id] ?? []).map((tag) => ({ token: tagToken('own', tag), group: 'own', label: tag }))
}

export function orderRowTags(order: Order, plan: Plan | null, index: TagIndex = EMPTY_TAG_INDEX): TagChip[] {
  const status = orderStatus(order, plan)
  const tags: TagChip[] = [
    { token: tagToken('skill', order.skill), group: 'skill', label: SKILL_RU[order.skill] },
    ...(order.required_transport
      ? [{ token: tagToken('transport', order.required_transport), group: 'transport' as const, label: TRANSPORT_RU[order.required_transport] }]
      : []),
    ...(order.district.trim() === '' ? [] : [{ token: tagToken('district', order.district), group: 'district' as const, label: order.district }]),
    ...(order.work_type.trim() === '' ? [] : [{ token: tagToken('work', order.work_type), group: 'work' as const, label: order.work_type }]),
    { token: tagToken('priority', order.priority), group: 'priority', label: priorityLabel(order) },
    { token: tagToken('status', status), group: 'status', label: statusLabel(status) },
    ...ownTags(index, 'order', order.id),
  ]
  return uniqueTags(tags)
}

export function engineerRowTags(engineer: Engineer, index: TagIndex = EMPTY_TAG_INDEX): TagChip[] {
  const tags: TagChip[] = [
    ...engineer.skills.map((skill) => ({ token: tagToken('skill', skill), group: 'skill' as const, label: SKILL_RU[skill] })),
    { token: tagToken('transport', engineer.transport), group: 'transport', label: TRANSPORT_RU[engineer.transport] },
    ...ownTags(index, 'engineer', engineer.id),
  ]
  return uniqueTags(tags)
}

export function orderStatus(order: Order, plan: Plan | null): 'planned' | 'unplaced' | 'cancelled' {
  if (order.attributes?.cancelled_at) {
    return 'cancelled'
  }
  if (plan !== null && !plan.routes.some((route) => route.stops.some((stop) => stop.order_id === order.id))) {
    return 'unplaced'
  }
  return 'planned'
}

export function matchesTagFilter(tags: TagChip[], selected: string[]): boolean {
  if (selected.length === 0) {
    return true
  }
  const groups = selectedGroups(selected)
  for (const [group, wanted] of groups) {
    if (!tags.some((tag) => tag.group === group && wanted.has(tag.token))) {
      return false
    }
  }
  return true
}

export function selectedGroups(selected: string[]): Map<TagGroupId, Set<string>> {
  const groups = new Map<TagGroupId, Set<string>>()
  for (const token of selected) {
    const normalized = token.trim().toLowerCase()
    const group = groupOf(normalized)
    if (group === null) {
      continue
    }
    const set = groups.get(group) ?? new Set<string>()
    set.add(normalized)
    groups.set(group, set)
  }
  return groups
}

export function toggledTag(selected: string[], token: string): string[] {
  return selected.includes(token) ? selected.filter((item) => item !== token) : [...selected, token]
}

export function uniqueTags(tags: TagChip[]): TagChip[] {
  const seen = new Set<string>()
  return tags.filter((tag) => {
    if (seen.has(tag.token)) {
      return false
    }
    seen.add(tag.token)
    return true
  })
}

export function availableTags(rows: TagChip[][]): TagChip[] {
  return uniqueTags(rows.flat())
}

export function groupedTags(tags: TagChip[]): [TagGroupId, TagChip[]][] {
  return TAG_GROUPS.map((group) => [group, tags.filter((tag) => tag.group === group)] as [TagGroupId, TagChip[]]).filter(([, items]) => items.length > 0)
}

function groupOf(token: string): TagGroupId | null {
  const group = token.slice(0, token.indexOf(':')) as TagGroupId
  return TAG_GROUPS.includes(group) ? group : null
}

function priorityLabel(order: Order): string {
  return order.priority === 'urgent' ? tr('ui.planning.order.urgent') : tr('ui.shell.tags.priority.normal')
}

function statusLabel(status: 'planned' | 'unplaced' | 'cancelled'): string {
  return tr(`ui.shell.lists.status.${status}`)
}

export function engineerFilterTags(filter: EngineerFilter): string[] {
  return [...filter.skills.map((skill) => tagToken('skill', skill)), ...filter.transports.map((transport) => tagToken('transport', transport))]
}

export function engineerFilterFromTags(selected: string[]): EngineerFilter {
  return {
    skills: (Object.keys(SKILL_RU) as Engineer['skills']).filter((skill) => selected.includes(tagToken('skill', skill))),
    transports: (Object.keys(TRANSPORT_RU) as Engineer['transport'][]).filter((transport) => selected.includes(tagToken('transport', transport))),
  }
}
