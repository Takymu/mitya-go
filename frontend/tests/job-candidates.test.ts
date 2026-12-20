import { describe, expect, it } from 'vitest'

import { blockedReasons } from '../src/components/useJobCandidates'
import type { Candidate, CandidateReasonCode } from '../src/types'

const blocked = (engineer_id: string, reason_code: CandidateReasonCode | null): Candidate => ({
  engineer_id,
  feasible: false,
  reason_code,
  reason: null,
  position: null,
  arrival: null,
  start: null,
  added_km: null,
  donor_removed_km: null,
  total_delta_km: null,
  shifted: [],
  preview_routes: {},
})

describe('blocked candidate reasons', () => {
  it('counts engineers per reason, most common first', () => {
    const rows = [blocked('E1', 'NO_EQUIPMENT'), blocked('E2', 'WINDOW'), blocked('E3', 'WINDOW'), blocked('E4', null)]
    expect(blockedReasons(rows)).toEqual([
      { code: 'WINDOW', count: 2 },
      { code: 'NO_EQUIPMENT', count: 1 },
      { code: null, count: 1 },
    ])
  })

  it('gives nothing when every engineer fits', () => {
    expect(blockedReasons([])).toEqual([])
  })
})
