/** A label the list does not hold yet: the base, else the base numbered from (2), case and spaces aside. */
import { describe, expect, it } from 'vitest'
import { uniqueLabel } from '../uniqueLabel'

describe('uniqueLabel', () => {
  it('keeps the base when no label holds it', () => {
    expect(uniqueLabel('ZeroSSL', [])).toBe('ZeroSSL')
    expect(uniqueLabel('ZeroSSL', ['Other'])).toBe('ZeroSSL')
  })

  it('numbers the base from (2), the first number free', () => {
    expect(uniqueLabel('ZeroSSL', ['ZeroSSL'])).toBe('ZeroSSL (2)')
    expect(uniqueLabel('ZeroSSL', ['zerossl', 'ZeroSSL (2)'])).toBe('ZeroSSL (3)')
    expect(uniqueLabel('ZeroSSL', ['ZeroSSL', 'ZeroSSL (3)'])).toBe('ZeroSSL (2)')
  })

  it('compares without case nor surrounding spaces', () => {
    expect(uniqueLabel('Main', [' main '])).toBe('Main (2)')
    expect(uniqueLabel('Main', ['MAIN', 'main (2)'])).toBe('Main (3)')
  })
})
