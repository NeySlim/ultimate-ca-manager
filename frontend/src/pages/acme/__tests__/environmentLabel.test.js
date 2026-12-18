import { describe, expect, it } from 'vitest'
import { environmentLabel } from '../environmentLabel'

const t = (key) => key

describe('environmentLabel', () => {
  it('names the two Let\'s Encrypt environments', () => {
    expect(environmentLabel(t, 'production')).toBe('acme.production')
    expect(environmentLabel(t, 'staging')).toBe('acme.staging')
  })

  it('does not call another CA a staging run', () => {
    expect(environmentLabel(t, 'custom')).toBe('acme.environmentCustom')
  })
})
