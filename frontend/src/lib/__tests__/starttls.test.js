import { describe, it, expect } from 'vitest'
import { PROTOCOLS, autoProtocol, protocolLabel, protocolOptions, retryProtocol } from '../starttls'

const t = (key) => key

describe('STARTTLS protocol choice (#496)', () => {
  it('lists the protocols the server accepts, auto first', () => {
    expect(PROTOCOLS).toEqual(['auto', 'tls', 'smtp', 'imap', 'pop3', 'ldap', 'ftp'])
    expect(protocolOptions(t).map((o) => o.value)).toEqual(PROTOCOLS)
  })

  it('names a STARTTLS protocol, and translates auto and direct TLS', () => {
    expect(protocolLabel('pop3', t)).toBe('POP3 (STARTTLS)')
    expect(protocolLabel('tls', t)).toBe('common.protocolTls')
    expect(protocolLabel(undefined, t)).toBe('common.protocolAuto')
  })

  it('reads the port as auto does, the same table as the server', () => {
    expect([25, 587, 143, 110, 389, 21, 443, '587'].map(autoProtocol)).toEqual(['smtp', 'smtp', 'imap', 'pop3', 'ldap', 'ftp', 'tls', 'smtp'])
  })

  it('retries in auto what auto chose, and keeps an explicit protocol', () => {
    expect(retryProtocol('smtp', 25)).toBe('auto')
    expect(retryProtocol('tls', 443)).toBe('auto')
    expect(retryProtocol(undefined, 587)).toBe('auto')
    expect(retryProtocol('tls', 587)).toBe('tls')
    expect(retryProtocol('smtp', 2525)).toBe('smtp')
    expect(retryProtocol('imap', 25)).toBe('imap')
  })

  it('retries in auto a protocol it does not know (an edited archive)', () => {
    expect(retryProtocol('gopher', 587)).toBe('auto')
  })
})
