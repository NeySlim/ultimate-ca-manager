/**
 * The refusals of a tool's import read in the page language: a CA holding a later certificate
 * of the key is a refusal, never counted as already stored (#504).
 */
import { describe, it, expect } from 'vitest'
import { isAlreadyStored, refusalText } from '../importCertificate'

const t = (key) => key
const refusal = (code) => {
  const message = 'CA "Root" (ID 5) already holds a later certificate for this key'
  return Object.assign(new Error(message), { status: 409, data: { message, detail: message, details: { code } } })
}

describe('importCertificate refusals', () => {
  it('names the later certificate held, not a generic conflict', () => {
    expect(refusalText(t, refusal('later_certificate_held'))).toBe('cas.laterCertificateHeld')
    expect(isAlreadyStored(refusal('later_certificate_held'))).toBe(false)
  })

  it('keeps already_stored as the stored record', () => {
    expect(isAlreadyStored(refusal('already_stored'))).toBe(true)
  })
})
