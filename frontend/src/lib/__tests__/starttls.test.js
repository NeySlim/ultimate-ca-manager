import { describe, it, expect } from 'vitest'
import { PROTOCOLS, protocolLabel, protocolOptions } from '../starttls'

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
})
