import { expect, it } from 'vitest'

import { EMPTY_TAG_INDEX, ownTags, tagIndex } from './tags-filter'

it.each(['constructor', '__proto__', 'toString'])('keeps imported ID %s separate from object properties', (id) => {
  expect(ownTags(EMPTY_TAG_INDEX, 'order', id)).toEqual([])
  expect(ownTags(EMPTY_TAG_INDEX, 'engineer', id)).toEqual([])
  const index = tagIndex([{ tag: 'Важное', targets: [{ target_kind: 'order', target_id: id }, { target_kind: 'engineer', target_id: id }] }])
  expect(ownTags(index, 'order', id).map((tag) => tag.label)).toEqual(['Важное'])
  expect(ownTags(index, 'engineer', id).map((tag) => tag.label)).toEqual(['Важное'])
})
