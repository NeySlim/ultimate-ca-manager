import { describe, it, expect } from 'vitest'
import { DN_TOKENS, dnLabel } from '../dnLabel'

const identity = (key) => key

describe('dnLabel', () => {
  it('maps each common.* subject attribute to its token', () => {
    expect(DN_TOKENS).toEqual({
      commonName: 'CN', country: 'C', state: 'ST', locality: 'L', organization: 'O', orgUnit: 'OU',
    })
  })

  it('renders the translation plus the token', () => {
    expect(dnLabel(identity, 'commonName')).toBe('common.commonName (CN)')
    expect(dnLabel((key) => ({ 'common.orgUnit': 'Organizational unit' })[key], 'orgUnit'))
      .toBe('Organizational unit (OU)')
  })

  it('rejects an attribute it does not know', () => {
    expect(() => dnLabel(identity, 'email')).toThrow('Unknown DN attribute: email')
    expect(() => dnLabel(identity, 'stateProvince')).toThrow('Unknown DN attribute: stateProvince')
  })
})
