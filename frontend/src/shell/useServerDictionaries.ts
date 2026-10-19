import { useEffect, useState } from 'react'

import { useLang } from '../i18n/I18nProvider'
import type { ServerDictionaries } from '../i18n/i18n'
import { dictionaries } from '../kernel/client'
import type { KernelState } from '../kernel/useKernel'

export function useServerDictionaries(kernel: KernelState, planId: string | null): ServerDictionaries | undefined {
  const lang = useLang()
  const [server, setServer] = useState<ServerDictionaries>()

  useEffect(() => {
    if (kernel !== 'on') {
      setServer(undefined)
      return
    }
    let current = true
    dictionaries(lang, planId)
      .then((loaded) => current && setServer({ [lang]: loaded }))
      .catch(() => current && setServer(undefined))
    return () => {
      current = false
    }
  }, [kernel, lang, planId])

  return server
}
