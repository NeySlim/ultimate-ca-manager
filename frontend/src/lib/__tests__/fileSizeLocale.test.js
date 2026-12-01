import { describe, it, expect } from 'vitest'
import { formatBytes, formatPercent } from '../fileSize'

describe('formatBytes', () => {
  it('writes the size in the reader units', () => {
    expect(formatBytes(2.5 * 1024 * 1024, 'en')).toBe('2.5 MB')
    expect(formatBytes(2.5 * 1024 * 1024, 'fr')).toBe('2,5\u00a0Mo')
    expect(formatPercent(55.8, 'fr')).toBe('55,8\u00a0%')
    expect(formatPercent(55.8, 'en')).toBe('55.8%')
    expect(formatBytes(1536, 'en')).toBe('2 kB')
    expect(formatBytes(0, 'en')).toBe('0 byte')
  })
})

