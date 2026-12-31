/** What a downloaded file says of its chain, read from its headers. */
import { describe, expect, it, vi } from 'vitest'
import { chainGapOf, chainGapText, warnChainGap } from '../chainGap'

const headers = (h) => new Headers(h)
const t = (key, o) => `${key}|${o?.name ?? ''}`

describe('chainGapOf', () => {
  it('decodes the name of the missing issuer', () => {
    expect(chainGapOf(headers({ 'X-Chain-Incomplete': 'direct', 'X-Chain-Missing-Issuer': 'CN=Autorit%C3%A9 100%25,O=X' })))
      .toEqual({ position: 'direct', missing_issuer: 'CN=Autorité 100%,O=X' })
  })
  it('is null without a gap to tell', () => {
    expect(chainGapOf(headers({}))).toBeNull()
    expect(chainGapOf(headers({ 'X-Chain-Incomplete': 'not-included' }))).toBeNull()
  })
  it('keeps a name it cannot decode', () => {
    expect(chainGapOf(headers({ 'X-Chain-Incomplete': 'upper', 'X-Chain-Missing-Issuer': 'CN=%E0' })).missing_issuer).toBe('CN=%E0')
  })
})

describe('warnChainGap', () => {
  it('warns once the file is there, and only then', () => {
    const showWarning = vi.fn()
    warnChainGap({ chainGap: { position: 'upper', missing_issuer: 'CN=Root' } }, t, showWarning)
    expect(showWarning).toHaveBeenCalledWith('export.chainGap.upper|Root')
    warnChainGap({}, t, showWarning)
    warnChainGap(undefined, t, showWarning)
    expect(showWarning).toHaveBeenCalledTimes(1)
  })
  it('shows the whole name when it has no CN', () => {
    expect(chainGapText({ position: 'direct', missing_issuer: 'O=Example,OU=PKI' }, t)).toBe('export.chainGap.direct|O=Example,OU=PKI')
  })
})
