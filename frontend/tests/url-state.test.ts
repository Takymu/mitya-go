import { afterEach, describe, expect, it, vi } from 'vitest'
import { readUrlState, writeUrlState } from '../src/state/url-state'
import { currentUrlState, updateUrlState } from '../src/state/useUrlState'
import type { ListUrlState } from '../src/state/url-state'

const full: ListUrlState = {
  day: 'demo',
  plan: 'p0121',
  selection: { orders: ['V-001', 'V-002'], engineers: ['E1'] },
  at: 847,
  page: 'engineer-app.day',
  tags: [],
}

describe('url state', () => {
  it('writes keys in a fixed order and reads the same state back', () => {
    const search = writeUrlState(full)

    expect(search).toBe('?day=demo&plan=p0121&orders=V-001,V-002&engineers=E1&at=847&page=engineer-app.day')
    expect(readUrlState(search)).toEqual(full)
  })

  it('drops a minute outside the day or not a whole number', () => {
    for (const at of ['1440', '-1', '12.5', '1e3', 'abc', ' 5', '']) {
      expect(readUrlState(`?at=${encodeURIComponent(at)}`).at).toBeNull()
    }
    expect(readUrlState('?at=0').at).toBe(0)
    expect(readUrlState('?at=1439').at).toBe(1439)
  })

  it('drops ids that do not match the id pattern and keeps the valid ones', () => {
    const state = readUrlState(`?day=${encodeURIComponent('<script>')}&plan=${'p'.repeat(81)}&orders=V-1,bad%20id,,V:2&engineers=E_1.a`)

    expect(state.day).toBeNull()
    expect(state.plan).toBeNull()
    expect(state.selection).toEqual({ orders: ['V-1', 'V:2'], engineers: ['E_1.a'] })
  })

  it('drops a page that is not a plugin id and a page name', () => {
    for (const page of ['engineer-app', 'Engineer-App.day', '.day', 'engineer-app.', 'engineer-app.day/../x', 'a.b.c']) {
      expect(readUrlState(`?page=${encodeURIComponent(page)}`).page).toBeNull()
    }
    expect(readUrlState('?page=engineer-app.day').page).toBe('engineer-app.day')
  })

  it('drops ids that are path steps or object keys and repeated ids', () => {
    const state = readUrlState('?day=..&plan=__proto__&orders=.,constructor,V-1,V-1,toString&engineers=E1,E1')

    expect(state.day).toBeNull()
    expect(state.plan).toBeNull()
    expect(state.selection).toEqual({ orders: ['V-1'], engineers: ['E1'] })
  })

  it('keeps at most 50 different ids in a list', () => {
    const ids = Array.from({ length: 51 }, (_, index) => `V-${index}`)

    const state = readUrlState(`?orders=V-0,${ids.join(',')}`)

    expect(state.selection.orders).toEqual(ids.slice(0, 50))
  })

  it('keeps at most 50 ids in a list', () => {
    const ids = Array.from({ length: 51 }, (_, index) => `V-${index}`)

    const state = readUrlState(`?orders=${ids.join(',')}`)

    expect(state.selection.orders).toEqual(ids.slice(0, 50))
  })

  it('does not write empty keys', () => {
    const empty: ListUrlState = { day: null, plan: null, selection: { orders: [], engineers: [] }, at: null, page: null, tags: [] }

    expect(writeUrlState(empty)).toBe('')
    expect(writeUrlState({ ...empty, at: 0, selection: { orders: [], engineers: ['E1'] } })).toBe('?engineers=E1&at=0')
  })

  it('does not write values the reader would drop', () => {
    const state: ListUrlState = { ...full, day: 'bad day', selection: { orders: ['V-1', 'a&b=c'], engineers: [] }, at: 2000 }

    expect(writeUrlState(state)).toBe('?plan=p0121&orders=V-1&page=engineer-app.day')
  })

  it('keeps other keys of the current address after its own', () => {
    const search = writeUrlState(full, '?map=classic&day=old&at=5')

    expect(search).toBe('?day=demo&plan=p0121&orders=V-001,V-002&engineers=E1&at=847&page=engineer-app.day&map=classic')
  })

  it('writes and reads selected tags, including own tags with spaces', () => {
    const state: ListUrlState = { ...full, tags: ['skill:local', 'own:срочный клиент'] }

    const search = writeUrlState(state)

    expect(search).toContain('tag=skill%3Alocal')
    expect(search).toContain(`tag=${encodeURIComponent('own:срочный клиент')}`)
    expect(readUrlState(search).tags).toEqual(['skill:local', 'own:срочный клиент'])
  })

  it('canonicalizes tag tokens when reading and writing', () => {
    const state = readUrlState(`?tag=${encodeURIComponent('Own:СРОЧНО')}&tag=${encodeURIComponent('skill: LOCAL ')}`)

    expect(state.tags).toEqual(['own:срочно', 'skill:local'])
    expect(readUrlState(writeUrlState({ ...full, tags: ['Own:СРОЧНО', 'skill: LOCAL '] })).tags).toEqual(['own:срочно', 'skill:local'])
  })

  it('drops tag values without a known group or with control characters', () => {
    const state = readUrlState(`?tag=skill%3Alocal&tag=other%3Ax&tag=own%3A&tag=${encodeURIComponent('own:плохой\u0007')}`)

    expect(state.tags).toEqual(['skill:local'])
  })
})

describe('shared url state', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('merges updates from two places into one address', () => {
    const location = { pathname: '/', search: '?map=classic', hash: '#top' }
    const replaceState = vi.fn((_state: unknown, _title: string, url: string) => {
      location.search = new URL(url, 'http://localhost').search
    })
    vi.stubGlobal('window', Object.assign(new EventTarget(), { location, history: { state: null, replaceState } }))

    updateUrlState((previous) => ({ ...previous, at: 600 }))
    updateUrlState((previous) => ({ ...previous, selection: { orders: ['V-1'], engineers: [] } }))
    updateUrlState((previous) => previous)

    expect(replaceState).toHaveBeenCalledTimes(2)
    expect(replaceState).toHaveBeenLastCalledWith(null, '', '/?orders=V-1&at=600&map=classic#top')
    expect(currentUrlState()).toMatchObject({ at: 600, selection: { orders: ['V-1'], engineers: [] } })
  })
})
