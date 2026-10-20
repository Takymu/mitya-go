import { useEffect, useState } from 'react'

import { query } from '../../kernel/client'
import type { Message } from '../../kernel/types'

export interface Presence {
  engineer_id: string
  linked: boolean
  online: boolean
  last_seen_s: number | null
  source: string
  message: Message
}

export const PRESENCE_QUERY = 'engineer-link.presence'

const REFRESH_MS = 15_000

export function usePresence(dayId: string | null, at: number | null): Presence[] | Error | null {
  const [presence, setPresence] = useState<Presence[] | Error | null>(null)

  useEffect(() => {
    let current = true
    const load = () => {
      query<Presence[]>(PRESENCE_QUERY, presenceArgs(dayId, at))
        .then((items) => {
          if (current) {
            setPresence(items)
          }
        })
        .catch((error: unknown) => {
          if (current) {
            setPresence(error instanceof Error ? error : new Error(String(error)))
          }
        })
    }
    load()
    const timer = window.setInterval(load, REFRESH_MS)
    return () => {
      current = false
      window.clearInterval(timer)
    }
  }, [dayId, at])

  return presence
}

export function engineerAppUrl(engineerId: string, base: string = window.location.href): string {
  const url = new URL(base)
  url.search = new URLSearchParams({ page: 'engineer-app.day', engineers: engineerId }).toString()
  url.hash = ''
  return url.toString()
}

function presenceArgs(dayId: string | null, at: number | null): Record<string, unknown> {
  const args: Record<string, unknown> = {}
  if (dayId !== null) {
    args.day_id = dayId
  }
  if (at !== null) {
    args.at = at
  }
  return args
}
