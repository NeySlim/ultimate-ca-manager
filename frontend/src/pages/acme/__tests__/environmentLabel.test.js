import { describe, expect, it } from 'vitest'
import { environmentLabel } from '../environmentLabel'
import en from '../../../i18n/locales/en.json'

const t = (key) => key

describe('environmentLabel', () => {
  it('names the two Let\'s Encrypt environments', () => {
    expect(environmentLabel(t, 'production')).toBe('acme.production')
    expect(environmentLabel(t, 'staging')).toBe('acme.staging')
  })

  it('does not call another CA a staging run', () => {
    expect(environmentLabel(t, 'custom')).toBe('acme.customCA')
  })

  // The pages' tests mock t: the key the helper names must exist in the real catalogue
  it('names keys the English catalogue holds', () => {
    for (const environment of ['production', 'staging', 'custom']) {
      const [ns, key] = environmentLabel(t, environment).split('.')
      expect(en[ns][key], environment).toEqual(expect.any(String))
    }
  })
})
