import { describe, it, expect } from 'vitest'
import { ssoTestPassed } from '../ssoTestVerdict'

describe('ssoTestPassed', () => {
  it('passes on data.success true, or on the status an older node sends', () => {
    expect(ssoTestPassed({ data: { success: true, status: 'success' } })).toBe(true)
    expect(ssoTestPassed({ data: { success: true } })).toBe(true)
    expect(ssoTestPassed({ data: { status: 'success' } })).toBe(true)
  })

  it('fails on success false whatever the status, and on an answer without a verdict', () => {
    expect(ssoTestPassed({ data: { success: false, status: 'success' } })).toBe(false)
    expect(ssoTestPassed({ data: {} })).toBe(false)
    expect(ssoTestPassed({})).toBe(false)
    expect(ssoTestPassed(null)).toBe(false)
  })
})
