import type { FieldArgs, FieldView } from '../kernel/types'
import type { Transport } from './store'

const PAGE_SIZE = 500

export async function readField(transport: Transport, args: FieldArgs): Promise<FieldView> {
  if (args.since_s != null || args.limit_per_engineer !== undefined) {
    return transport.query('kernel.field', args as unknown as Record<string, unknown>)
  }
  let since: number | null = null
  const engineers: FieldView['engineers'] = {}
  for (;;) {
    const page = await transport.query<FieldView>('kernel.field', since === null ? { ...args } : { ...args, since_s: since, limit_per_engineer: PAGE_SIZE })
    const full = Object.values(page.engineers).filter((engineer) => engineer.marks.length === PAGE_SIZE)
    for (const [id, engineer] of Object.entries(page.engineers)) {
      const earlier = engineers[id]?.marks.filter((mark) => since !== null && mark.t_s <= since) ?? []
      const marks = [...earlier, ...engineer.marks].slice(-PAGE_SIZE)
      engineers[id] = { ...engineer, marks, last_mark_s: marks.at(-1)?.t_s ?? null }
    }
    if (full.length === 0) {
      return { engineers }
    }
    since = Math.max(0, Math.min(...full.map((engineer) => engineer.marks.at(-1)!.t_s)) - 1)
  }
}
