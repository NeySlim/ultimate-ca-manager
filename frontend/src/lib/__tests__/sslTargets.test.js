/**
 * The SSL Checker's list of hosts (#480): one entry per line, read in the browser before any check,
 * so a line that cannot be checked is named before the first connection.
 */
import { describe, it, expect } from 'vitest'
import { parseSslTargets, MAX_SSL_TARGETS } from '../sslTargets'

const targets = (text, port = 443) => parseSslTargets(text, port).targets.map(({ hostname, port: p }) => `${hostname}|${p}`)

describe('parseSslTargets', () => {
  it('reads a host, a host and port, a bracketed IPv6 with its port and an https URL', () => {
    expect(targets('example.com\nexample.org:8443\n[2001:db8::1]:9443\nhttps://example.net:4443/path?q=1')).toEqual([
      'example.com|443', 'example.org|8443', '2001:db8::1|9443', 'example.net|4443',
    ])
  })

  it('gives the port field to a line without one, 443 to an https URL without one', () => {
    expect(targets('example.com\n[2001:db8::2]\n2001:db8::3\nhttps://example.net/', 8443)).toEqual([
      'example.com|8443', '2001:db8::2|8443', '2001:db8::3|8443', 'example.net|443',
    ])
  })

  it('reads an https URL with an IPv6 address', () => {
    expect(targets('https://[2001:db8::4]:8443/')).toEqual(['2001:db8::4|8443'])
  })

  it('skips blank lines and surrounding spaces', () => {
    expect(targets('\n  example.com  \n\n')).toEqual(['example.com|443'])
  })

  it('removes a repeated entry, the same host and port written another way included', () => {
    const parsed = parseSslTargets('example.com\nEXAMPLE.com:443\nhttps://example.com/\nexample.com.\nexample.com:8443', 443)
    expect(parsed.targets.map((x) => `${x.hostname}|${x.port}`)).toEqual(['example.com|443', 'example.com|8443'])
    expect(parsed.duplicates).toBe(3)
  })

  it('names each line that cannot be checked, with its number and why', () => {
    const parsed = parseSslTargets('ok.example.com\nhttp://plain.example.com\nhost:0\nhost:70000\nhas space.example.com\n[2001:db8::1\nhost:abc\nftp://x', 443)
    expect(parsed.targets).toHaveLength(1)
    expect(parsed.invalid.map(({ line, reason }) => `${line}:${reason}`)).toEqual([
      '2:scheme', '3:port', '4:port', '5:host', '6:host', '7:port', '8:scheme',
    ])
    expect(parsed.invalid[0].text).toBe('http://plain.example.com')
  })

  it('names a bad port in an https URL as a bad port, never as a bad host', () => {
    const parsed = parseSslTargets('https://h.example.com:0/\nhttps://h.example.com:65536\nhttps://[2001:db8::1]:0/\nhttps://h.example.com:65535/', 443)
    expect(parsed.invalid.map(({ line, reason }) => `${line}:${reason}`)).toEqual(['1:port', '2:port', '3:port'])
    expect(parsed.targets.map(({ hostname, port }) => `${hostname}|${port}`)).toEqual(['h.example.com|65535'])
  })

  it('reads the port after the credentials of an https URL, never inside them', () => {
    const parsed = parseSslTargets('https://user:pass@example.com\nhttps://user:pass@example.org:8443/\nhttps://u:p@x@example.net:0/\nhttps://user:pass@[2001:db8::5]:9443/', 443)
    expect(parsed.invalid.map(({ line, reason }) => `${line}:${reason}`)).toEqual(['3:port'])
    expect(parsed.targets.map(({ hostname, port }) => `${hostname}|${port}`))
      .toEqual(['example.com|443', 'example.org|8443', '2001:db8::5|9443'])
  })

  it('counts the entries beyond the limit, never silently dropping them', () => {
    const lines = Array.from({ length: MAX_SSL_TARGETS + 2 }, (_, i) => `h${i}.example.com`).join('\n')
    const parsed = parseSslTargets(lines, 443)
    expect(MAX_SSL_TARGETS).toBe(10)
    expect(parsed.targets).toHaveLength(MAX_SSL_TARGETS + 2)
    expect(parsed.tooMany).toBe(true)
    expect(parseSslTargets(lines.split('\n').slice(0, MAX_SSL_TARGETS).join('\n'), 443).tooMany).toBe(false)
  })

  it('counts the limit after the repeated entries are removed', () => {
    const lines = Array.from({ length: MAX_SSL_TARGETS }, (_, i) => `h${i}.example.com`).concat(['h0.example.com']).join('\n')
    expect(parseSslTargets(lines, 443).tooMany).toBe(false)
  })

  it('reads the port field as a single check did: a number as given, else 443', () => {
    expect(targets('example.com', 'x')).toEqual(['example.com|443'])
    expect(targets('example.com', '')).toEqual(['example.com|443'])
    expect(targets('example.com', '8443')).toEqual(['example.com|8443'])
  })
})
