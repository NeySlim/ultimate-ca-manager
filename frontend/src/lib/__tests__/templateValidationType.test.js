/** CA/Browser Forum validation type (#477): derived from the policy OIDs text and written back to it. */
import { describe, it, expect } from 'vitest'
import { validationTypeOf, withValidationType, templateValidationType, VALIDATION_TYPES } from '../templateExtensions'

const DV = '2.23.140.1.2.1', OV = '2.23.140.1.2.2', IV = '2.23.140.1.2.3', EV = '2.23.140.1.1'

describe('validationTypeOf', () => {
  it('names the one reserved OID', () => {
    expect(validationTypeOf(`1.2.3.4\n${OV}`)).toBe('ov')
    expect(validationTypeOf(EV)).toBe('ev')
    expect(validationTypeOf(`${IV}, 1.2.3`)).toBe('iv')
  })

  it('is empty without one and a conflict with two', () => {
    expect(validationTypeOf('1.2.3.4')).toBe('')
    expect(validationTypeOf('')).toBe('')
    expect(validationTypeOf(`${DV}\n${OV}`)).toBe('conflict')
  })
})

describe('withValidationType', () => {
  it('puts exactly the chosen OID first and keeps the others', () => {
    expect(withValidationType(`0.4.0.194112.1.4\n${DV}\n${EV}`, 'ov')).toBe(`${OV}\n0.4.0.194112.1.4`)
  })

  it('None removes the four and nothing else', () => {
    expect(withValidationType(`${DV}\n1.2.3.4\n${IV}`, '')).toBe('1.2.3.4')
  })

  it('maps each type to its BR OID', () => {
    expect(Object.fromEntries(VALIDATION_TYPES.map((v) => [v.key, v.oid]))).toEqual({ dv: DV, ov: OV, iv: IV, ev: EV })
  })
})

describe('templateValidationType', () => {
  it('reads a stored template', () => {
    expect(templateValidationType({ extensions_template: { certificate_policies: ['1.2.3', EV] } })).toBe('ev')
    expect(templateValidationType({ extensions_template: { certificate_policies: [DV, EV] } })).toBe('conflict')
    expect(templateValidationType({ extensions_template: {} })).toBe('')
    expect(templateValidationType(null)).toBe('')
  })
})
