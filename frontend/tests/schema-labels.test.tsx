// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { setLang, setServerDictionaries } from '../src/i18n/i18n'
import type { SettingsSchema } from '../src/kernel/types'
import { SchemaForm } from '../src/settings/SchemaForm'

const roots: ReturnType<typeof createRoot>[] = []
afterEach(async () => {
  for (const root of roots.splice(0)) {
    await act(async () => root.unmount())
  }
  document.body.replaceChildren()
  setServerDictionaries({})
  vi.unstubAllGlobals()
})

it.each([
  ['start-office', ['base', 'office'], ['С выездной базы', 'Из офиса']],
  ['emergency-reserve', ['off', 'full', 'partial', 'target'], ['Выключен', 'Целые смены', 'Часть смены', 'По времени реакции']],
])('translates %s settings without changing enum values', async (namespace, values, labels) => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  setLang('ru')
  setServerDictionaries({ ru: { [namespace]: { title: 'Плагин' } } })
  const schema: SettingsSchema = { type: 'object', additionalProperties: false, properties: { mode: { type: 'string', title: 'Mode', enum: values, default: values[0] } } }
  const changed = vi.fn()
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  roots.push(root)
  await act(async () => root.render(<SchemaForm namespace={namespace} schema={schema} values={{ mode: values[0] }} problems={{}} onChange={changed} />))
  expect(host.querySelector('.field-label')?.textContent).toBe('Режим')
  expect([...host.querySelectorAll('option')].map((option) => option.textContent)).toEqual(labels)
  const select = host.querySelector('select')!
  await act(async () => { select.value = values[1]; select.dispatchEvent(new Event('change', { bubbles: true })) })
  expect(changed).toHaveBeenCalledWith({ mode: values[1] })
})
