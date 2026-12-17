import { describe, it, expect } from 'vitest'
import { soleImported, translatedWarnings } from '../importResult'

const result = (ids) => ({ imported_ids: { cas: [], certificates: [], csrs: [], ...ids } })

describe('soleImported', () => {
  it('names the one object an import created', () => {
    expect(soleImported(result({ cas: [4] }))).toEqual({ type: 'ca', id: 4 })
    expect(soleImported(result({ certificates: [7] }))).toEqual({ type: 'certificate', id: 7 })
    expect(soleImported(result({ csrs: [9] }))).toEqual({ type: 'csr', id: 9 })
  })

  it('names the one CA an import completed as a CA (#504)', () => {
    expect(soleImported(result({ completed_cas: [5] }))).toEqual({ type: 'ca', id: 5 })
    expect(soleImported(result({ completed_cas: [5], certificates: [2] }))).toBeNull()
  })

  it('names none when several were created, across types or not', () => {
    expect(soleImported(result({ cas: [1], certificates: [2] }))).toBeNull()
    expect(soleImported(result({ certificates: [2, 3] }))).toBeNull()
  })

  it('names none when the import failed and was rolled back', () => {
    expect(soleImported({ ...result({ cas: [4] }), success: false })).toBeNull()
  })

  it('names none when nothing was created', () => {
    expect(soleImported(result({}))).toBeNull()
    expect(soleImported({ keys_matched: 1 })).toBeNull()
    expect(soleImported(undefined)).toBeNull()
  })
})

describe('translatedWarnings (#504)', () => {
  const t = (key, vars) => `${key}:${vars.name}:${vars.id}`
  it('puts the keyless duplicate in the page language, in its place', () => {
    const message = 'CA "Copy" (ID 9) holds the same certificate without its key'
    const data = { warnings: ['first', message],
                   warning_details: [{ code: 'keyless_duplicate_ca', duplicate_id: 9, duplicate_name: 'Copy', message }] }
    expect(translatedWarnings(data, t)).toEqual(['first', 'cas.keylessDuplicate:Copy:9'])
  })
  it('keeps every other warning as sent', () => {
    expect(translatedWarnings({ warnings: ['a'], warning_details: [{ code: 'cross_certificate_attached' }] }, t)).toEqual(['a'])
    expect(translatedWarnings(undefined, t)).toEqual([])
  })
})
