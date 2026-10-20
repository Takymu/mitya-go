/// <reference types="vite/client" />
import IntlMessageFormat, { type Formatters } from 'intl-messageformat'

export const LANGS = ['ru', 'en'] as const
export type Lang = (typeof LANGS)[number]

export type Param = string | number | boolean | readonly string[]
export type Params = Record<string, Param>

export interface Message {
  key: string
  params?: Params
}

export type Translator = (keyOrMessage: string | Message, params?: Params) => string
export type Dictionary = Record<string, string>
export type Dictionaries = Record<Lang, Dictionary>
export type Namespaces = Record<string, Dictionary>
export type ServerDictionaries = Partial<Record<Lang, Namespaces>>

const FALLBACK_LANG: Lang = 'ru'
const LANG_KEY = 'ui-lang'
const KEY_PATTERN = /^[a-z][a-z0-9-]*(\.[a-z0-9][a-z0-9-]*)+$/
const UI_FILE_PATTERN = /\/([a-z0-9-]+)\.(ru|en)\.json$/
const MINUTE_MS = 60_000

const UI_NAMESPACES = uiNamespaces(import.meta.glob<Dictionary>('./ui/*.json', { eager: true, import: 'default' }))

const PLUGIN_NAMESPACES = pluginNamespaces(import.meta.glob<Dictionary>('../plugins/*/i18n/*.json', { eager: true, import: 'default' }))

let lang: Lang = storedLang()
let server: ServerDictionaries = {}
let active: Translator = createTranslator(lang, dictionariesWith(server))
const listeners = new Set<() => void>()

export function tr(keyOrMessage: string | Message, params?: Params): string {
  return active(keyOrMessage, params)
}

export function currentLang(): Lang {
  return lang
}

export function currentTranslator(): Translator {
  return active
}

export function setLang(next: Lang): void {
  lang = next
  storeLang(next)
  activate()
}

export function setServerDictionaries(next: ServerDictionaries): void {
  server = next
  activate()
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function createTranslator(lang: Lang, dictionaries: Dictionaries): Translator {
  const compiled = new Map<string, IntlMessageFormat>()

  function compile(locale: Lang, key: string): IntlMessageFormat {
    const cacheKey = `${locale}:${key}`
    let format = compiled.get(cacheKey)
    if (!format) {
      format = new IntlMessageFormat(dictionaries[locale][key], locale, undefined, { formatters: MESSAGE_FORMATTERS, ignoreTag: true })
      compiled.set(cacheKey, format)
    }
    return format
  }

  function translate(key: string, params: Params, message = false): string {
    if (KEY_PATTERN.test(key) && !Object.hasOwn(dictionaries[lang], key)) {
      warnInDevelopment(`i18n: no ${lang} text for ${key}`)
    }
    const locale = [lang, FALLBACK_LANG].find((candidate) => Object.hasOwn(dictionaries[candidate], key))
    if (!locale) {
      return message || key.startsWith('kernel.') ? translate('ui.data.failed', {}) : key
    }

    try {
      return String(compile(locale, key).format(messageValues(locale, params)))
    } catch (error) {
      warnInDevelopment(`i18n: cannot format ${key}: ${error}`)
      return message || key.startsWith('kernel.') ? translate('ui.data.failed', {}) : key
    }
  }

  return (keyOrMessage, params = {}) => {
    if (typeof keyOrMessage === 'string') {
      return translate(keyOrMessage, params)
    }
    return translate(keyOrMessage.key, keyOrMessage.params ?? {})
  }
}

export class MinutesOfDayFormat extends Intl.DateTimeFormat {
  constructor(locales?: Intl.LocalesArgument, options?: Intl.DateTimeFormatOptions) {
    super(locales, { ...options, timeZone: 'UTC' })
  }

  format(minutes?: Date | number): string {
    return super.format(Number(minutes) * MINUTE_MS)
  }
}

const MESSAGE_FORMATTERS: Formatters = {
  getNumberFormat: (locales, options) => new Intl.NumberFormat(locales, options as Intl.NumberFormatOptions),
  getDateTimeFormat: (locales, options) => new MinutesOfDayFormat(locales, options),
  getPluralRules: (locales, options) => new Intl.PluralRules(locales, options),
}

function uiNamespaces(files: Record<string, Dictionary>): Record<Lang, Namespaces> {
  const namespaces: Record<Lang, Namespaces> = { ru: {}, en: {} }
  for (const [path, entries] of Object.entries(files)) {
    const match = UI_FILE_PATTERN.exec(path)
    if (!match) {
      throw new Error(`${path}: name an interface dictionary <area>.ru.json or <area>.en.json`)
    }
    namespaces[match[2] as Lang][`ui.${match[1]}`] = entries
  }
  return namespaces
}

function pluginNamespaces(files: Record<string, Dictionary>): Record<Lang, Namespaces> {
  const namespaces: Record<Lang, Namespaces> = { ru: {}, en: {} }
  for (const [path, entries] of Object.entries(files)) {
    const match = /\/plugins\/([a-z0-9-]+)\/i18n\/(ru|en)\.json$/.exec(path)
    if (match) {
      namespaces[match[2] as Lang][match[1]] = entries
    }
  }
  return namespaces
}

function storedLang(): Lang {
  try {
    const stored = localStorage.getItem(LANG_KEY)
    return LANGS.find((option) => option === stored) ?? FALLBACK_LANG
  } catch {
    return FALLBACK_LANG
  }
}

function storeLang(next: Lang) {
  try {
    localStorage.setItem(LANG_KEY, next)
  } catch {
    return
  }
}

function activate() {
  active = createTranslator(lang, dictionariesWith(server))
  for (const listener of listeners) {
    listener()
  }
}

function dictionariesWith(server: ServerDictionaries): Dictionaries {
  return {
    ru: { ...flatten(PLUGIN_NAMESPACES.ru), ...flatten({ ...UI_NAMESPACES.ru, ...server.ru }) },
    en: { ...flatten(PLUGIN_NAMESPACES.en), ...flatten({ ...UI_NAMESPACES.en, ...server.en }) },
  }
}

function flatten(namespaces: Namespaces): Dictionary {
  const dictionary: Dictionary = {}
  for (const [namespace, entries] of Object.entries(namespaces)) {
    for (const [key, template] of Object.entries(entries)) {
      dictionary[`${namespace}.${key}`] = template
    }
  }
  return dictionary
}

function messageValues(locale: Lang, params: Params): Record<string, string | number | boolean> {
  const values: Record<string, string | number | boolean> = {}
  for (const [name, value] of Object.entries(params)) {
    if (typeof value === 'object') {
      values[name] = new Intl.ListFormat(locale).format(value)
      continue
    }
    values[name] = value
  }
  return values
}

function warnInDevelopment(text: string) {
  if (import.meta.env.DEV) {
    console.warn(text)
  }
}
