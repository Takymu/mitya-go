import { useCallback, useContext, useEffect, useMemo, useState } from 'react'

import { DataContext, useDayView, usePlanTree, usePlanView, usePluginQuery } from '../../data/hooks'
import { createDataStore } from '../../data/store'
import type { Loaded } from '../../data/store'
import { useT } from '../../i18n/I18nProvider'
import type { PlanTree, PlanView } from '../../kernel/types'
import { useUrlState } from '../../state/useUrlState'
import { EngineerDay } from './EngineerDay'
import { latestDay } from './engineer-day'
import { forgetToken, queryField, takeToken } from './field'
import './engineer-app.css'

const REFRESH_MS = 15_000

export function EngineerDayPage() {
  const [url] = useUrlState()
  const engineerId = url.selection.engineers[0] ?? null
  const t = useT()

  return (
    <div className="ea-stage">
      <main className="ea-app">
        {engineerId === null ? <Notice text={t('ui.engineer-app.not-found')} /> : <DevicePage key={engineerId} engineerId={engineerId} />}
      </main>
    </div>
  )
}

function DevicePage({ engineerId }: { engineerId: string }) {
  const t = useT()
  const parent = useContext(DataContext)
  const [token, setToken] = useState<string | null | undefined>(undefined)
  const store = useMemo(() => token == null ? null : createDataStore({
    ...parent.transport,
    query: <T,>(name: string, args: Record<string, unknown>) => queryField<T>(name, args, token),
  }), [parent, token])
  const deny = useCallback(() => {
    forgetToken(engineerId)
    setToken(null)
  }, [engineerId])

  useEffect(() => {
    setToken(takeToken(engineerId))
  }, [engineerId])

  if (token === undefined) {
    return <Notice text={t('ui.engineer-app.loading')} />
  }
  if (token === null || store === null) {
    return <Notice text={t('ui.engineer-app.access-denied')} />
  }

  return <DataContext.Provider value={store}><DeviceAccess engineerId={engineerId} token={token} onDenied={deny} /></DataContext.Provider>
}

function DeviceAccess({ engineerId, token, onDenied }: { engineerId: string; token: string; onDenied: () => void }) {
  const t = useT()
  const store = useContext(DataContext)
  const identity = usePluginQuery<{ engineer_id: string }>('engineer-link.me', {})
  if (identity.state === 'off' || (identity.error !== null && (identity.error.key !== 'ui.data.unreachable' || identity.data === null))) {
    const denied = identity.state === 'off' || identity.error?.key !== 'ui.data.unreachable'
    return <Notice text={t(denied ? 'ui.engineer-app.access-denied' : 'ui.data.unreachable')} onRetry={denied ? undefined : () => store.invalidate()} />
  }
  if (identity.data === null) {
    return <Notice text={t('ui.engineer-app.loading')} />
  }
  if (identity.data.engineer_id !== engineerId) {
    return <Notice text={t('ui.engineer-app.access-denied')} />
  }

  return <EngineerRoute engineerId={engineerId} token={token} onDenied={onDenied} />
}

function EngineerRoute({ engineerId, token, onDenied }: { engineerId: string; token: string; onDenied: () => void }) {
  const [url, setUrl] = useUrlState()
  const tree = usePlanTree()
  const plan = usePlanView(null)
  const day = useDayView(url.day, null)
  const store = useContext(DataContext)

  useEffect(() => {
    const found = tree.data === null ? null : latestDay(tree.data)
    if (url.day === null && found !== null) {
      setUrl((previous) => ({ ...previous, day: found }))
    }
  }, [url.day, tree.data, setUrl])
  useEffect(() => {
    const timer = window.setInterval(() => store.invalidate(), REFRESH_MS)
    return () => window.clearInterval(timer)
  }, [store])

  return (
    <Screen engineerId={engineerId} dayState={dayState(url.day, tree)} plan={plan} day={day} token={token} onDenied={onDenied} onRetry={() => store.invalidate()} />
  )
}

type DayState = 'ready' | 'loading' | 'none'

function dayState(dayId: string | null, tree: Loaded<PlanTree>): DayState {
  if (dayId !== null) {
    return 'ready'
  }
  if (tree.data !== null) {
    return latestDay(tree.data) === null ? 'none' : 'loading'
  }

  return tree.state === 'loading' ? 'loading' : 'none'
}

interface ScreenProps {
  engineerId: string | null
  dayState: DayState
  plan: Loaded<PlanView>
  day: ReturnType<typeof useDayView>
  token: string
  onDenied: () => void
  onRetry: () => void
}

function Screen({ engineerId, dayState, plan, day, token, onDenied, onRetry }: ScreenProps) {
  const t = useT()
  if (engineerId === null) {
    return <Notice text={t('ui.engineer-app.not-found')} />
  }
  if (dayState === 'none') {
    return <Notice text={t('ui.engineer-app.no-plan')} onRetry={onRetry} />
  }
  if (dayState === 'loading') {
    return <Notice text={t('ui.engineer-app.loading')} />
  }
  if (plan.data === null && plan.error !== null) {
    return <Notice text={t(plan.error)} onRetry={onRetry} />
  }
  if (plan.data === null) {
    return <Notice text={t(plan.state === 'off' ? 'ui.data.unreachable' : 'ui.engineer-app.loading')} />
  }

  const engineer = plan.data.engineers.find((item) => item.id === engineerId)
  if (engineer === undefined) {
    return <Notice text={t('ui.engineer-app.not-found')} />
  }
  if (plan.data.plan === null) {
    return <Notice text={t('ui.engineer-app.no-plan')} onRetry={onRetry} />
  }

  return <EngineerDay view={plan.data} plan={plan.data.plan} day={day.data} engineer={engineer} token={token} onDenied={onDenied} />
}

function Notice({ text, onRetry }: { text: string; onRetry?: () => void }) {
  const t = useT()

  return (
    <div className="ea-notice" role="status">
      <p>{text}</p>
      {onRetry && (
        <button type="button" className="ea-quiet" onClick={onRetry}>
          {t('ui.engineer-app.refresh')}
        </button>
      )}
    </div>
  )
}
