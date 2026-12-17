import { describe, expect, it } from 'vitest'
import { itemCount, timeAgo } from './format'

const NOW = new Date('2026-12-17T12:00:00Z')

describe('timeAgo', () => {
  it.each([
    ['2026-12-17T11:59:50Z', 'just now'],
    ['2026-12-17T11:55:00Z', '5 minutes ago'],
    ['2026-12-17T09:00:00Z', '3 hours ago'],
    ['2026-12-16T12:00:00Z', 'yesterday'],
    ['2026-12-15T12:00:00Z', '2 days ago'],
    ['2026-10-17T12:00:00Z', '2 months ago'],
    ['2024-12-17T12:00:00Z', '2 years ago'],
  ])('%s → %s', (iso, expected) => {
    expect(timeAgo(iso, NOW)).toBe(expected)
  })

  it('reads API times without a zone as UTC', () => {
    expect(timeAgo('2026-12-17T11:55:00', NOW)).toBe('5 minutes ago')
    expect(timeAgo('2026-12-17T11:55:00+00:00', NOW)).toBe('5 minutes ago')
  })
})

it('counts items', () => {
  expect([0, 1, 12].map(itemCount)).toEqual(['0 items', '1 item', '12 items'])
})
