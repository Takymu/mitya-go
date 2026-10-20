import { useEffect, useSyncExternalStore, type ReactNode } from 'react'

import { currentLang, currentTranslator, setServerDictionaries, subscribe, type Lang, type ServerDictionaries, type Translator } from './i18n'

export function I18nProvider({ server, children }: { server?: ServerDictionaries; children: ReactNode }) {
  const lang = useLang()

  useEffect(() => {
    document.documentElement.lang = lang
  }, [lang])
  useEffect(() => {
    setServerDictionaries(server ?? {})
  }, [server])

  return <>{children}</>
}

export function useT(): Translator {
  return useSyncExternalStore(subscribe, currentTranslator, currentTranslator)
}

export function useLang(): Lang {
  return useSyncExternalStore(subscribe, currentLang, currentLang)
}
