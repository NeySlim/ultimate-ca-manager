import { describe, it, expect } from 'vitest'
import { dnLabel } from '../dnLabel'

const identity = (key) => key

describe('dnLabel', () => {
  it('appends the DN token after each subject attribute name', () => {
    const tokens = {
      commonName: 'CN', country: 'C', state: 'ST', locality: 'L', organization: 'O', orgUnit: 'OU',
    }
    for (const [attr, token] of Object.entries(tokens)) {
      expect(dnLabel(identity, attr)).toBe(`common.${attr} (${token})`)
    }
  })

  it('uses the supplied translator and keeps the token', () => {
    expect(dnLabel((key) => ({ 'common.orgUnit': 'Organizational unit' })[key], 'orgUnit'))
      .toBe('Organizational unit (OU)')
  })

  it('rejects an attribute it does not know', () => {
    expect(() => dnLabel(identity, 'email')).toThrow('Unknown DN attribute: email')
    expect(() => dnLabel(identity, 'stateProvince')).toThrow('Unknown DN attribute: stateProvince')
  })
})
