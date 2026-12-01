import { describe, it, expect, vi, beforeEach } from 'vitest'
import { 
  cn, 
  safeJsonParse, 
  extractCN, 
  subjectText,
  extractData, 
  formatDate,
  formatSerialNumberHex,
  exportToCSV,
  exportToJSON,
  certificateNames,
  certificateLabel
} from '../utils'
import { setShowTime } from '../../stores/dateFormatStore'

describe('utils', () => {
  describe('cn', () => {
    it('merges class names', () => {
      expect(cn('foo', 'bar')).toBe('foo bar')
    })

    it('handles conditional classes', () => {
      expect(cn('foo', false && 'bar', 'baz')).toBe('foo baz')
    })

    it('merges tailwind classes correctly', () => {
      expect(cn('px-2 py-1', 'px-4')).toBe('py-1 px-4')
    })

    it('handles undefined and null', () => {
      expect(cn('foo', undefined, null, 'bar')).toBe('foo bar')
    })
  })

  describe('safeJsonParse', () => {
    it('parses valid JSON', () => {
      expect(safeJsonParse('{"a":1}')).toEqual({ a: 1 })
    })

    it('returns fallback for invalid JSON', () => {
      expect(safeJsonParse('invalid')).toEqual([])
    })

    it('returns fallback for null', () => {
      expect(safeJsonParse(null)).toEqual([])
    })

    it('returns fallback for empty string', () => {
      expect(safeJsonParse('')).toEqual([])
    })

    it('uses custom fallback', () => {
      expect(safeJsonParse('invalid', {})).toEqual({})
    })

    it('parses arrays', () => {
      expect(safeJsonParse('[1,2,3]')).toEqual([1, 2, 3])
    })
  })

  describe('extractCN', () => {
    it('extracts CN from subject', () => {
      expect(extractCN('CN=example.com,O=Org')).toBe('example.com')
    })

    it('handles CN only', () => {
      expect(extractCN('CN=test')).toBe('test')
    })

    it('returns full string if no CN', () => {
      expect(extractCN('O=Org,C=US')).toBe('O=Org,C=US')
    })

    it('handles empty string', () => {
      expect(extractCN('')).toBe('')
    })

    it('handles null', () => {
      expect(extractCN(null)).toBe('')
    })

    it('handles undefined', () => {
      expect(extractCN(undefined)).toBe('')
    })

    // decode-csr and the tools return the subject as a dict of attribute names (#462)
    it('reads the CN of a subject given as a dict', () => {
      expect(extractCN({ commonName: 'iLOGXP.home.arpa', organizationName: 'HPE' })).toBe('iLOGXP.home.arpa')
      expect(extractCN({ CN: 'short.example.com' })).toBe('short.example.com')
    })

    it('gives an empty string, never a TypeError, for a dict without CN or another value', () => {
      expect(extractCN({ organizationName: 'Org' })).toBe('')
      expect(extractCN({})).toBe('')
      expect(extractCN(42)).toBe('')
      expect(extractCN(['CN=x'])).toBe('')
    })
  })

  describe('subjectText', () => {
    it('writes a subject dict as a DN, CN first, then OU, O, L, ST, C', () => {
      expect(subjectText({
        commonName: 'iLOGXP.home.arpa', countryName: 'US', localityName: 'Americas',
        organizationName: 'Hewlett Packard Enterprise', organizationalUnitName: 'ISS', stateOrProvinceName: 'Houston',
      })).toBe('CN=iLOGXP.home.arpa, OU=ISS, O=Hewlett Packard Enterprise, L=Americas, ST=Houston, C=US')
    })

    it('keeps an attribute it has no short name for, and a DN string as it is', () => {
      expect(subjectText({ organizationName: 'Org', serialNumber: '42' })).toBe('O=Org, serialNumber=42')
      expect(subjectText('CN=a, O=b')).toBe('CN=a, O=b')
    })

    it('escapes each value as RFC 4514 section 2.4 asks, so the DN reads back as written', () => {
      expect(subjectText({ commonName: 'a+b', organizationName: 'Example, Inc.' })).toBe('CN=a\\+b, O=Example\\, Inc.')
      expect(subjectText({ organizationName: 'say "hi"; <x> \\ y' })).toBe('O=say \\"hi\\"\\; \\<x\\> \\\\ y')
      // '#' and a space only at the start, a space only at the end; '=' and inner spaces stay
      expect(subjectText({ commonName: '#1 a=b ' })).toBe('CN=\\#1 a=b\\ ')
      expect(subjectText({ commonName: ' x#' })).toBe('CN=\\ x#')
      expect(subjectText({ commonName: ' ' })).toBe('CN=\\ ')
      expect(subjectText({ commonName: 'nul\u0000' })).toBe('CN=nul\\00')
      expect(subjectText({ 'Unknown OID': 'v,w' })).toBe('Unknown OID=v\\,w')
    })

    it('gives an empty string for an empty or missing subject', () => {
      expect(subjectText({})).toBe('')
      expect(subjectText(null)).toBe('')
      expect(subjectText(undefined)).toBe('')
    })
  })

  describe('extractData', () => {
    it('extracts .data field by default', () => {
      expect(extractData({ data: [1, 2, 3] })).toEqual([1, 2, 3])
    })

    it('extracts specific key when provided', () => {
      expect(extractData({ items: [1, 2], count: 2 }, 'items')).toEqual([1, 2])
    })

    it('returns fallback for null', () => {
      expect(extractData(null, undefined, [])).toEqual([])
    })

    it('returns object itself if no .data field', () => {
      expect(extractData({ foo: 'bar' })).toEqual({ foo: 'bar' })
    })

    it('returns custom fallback', () => {
      expect(extractData(null, 'key', 'default')).toBe('default')
    })
  })

  describe('formatSerialNumberHex', () => {
    it('formats decimal serial as colon-separated hex', () => {
      expect(formatSerialNumberHex('406584939640065587371689749107479415526363616011'))
        .toBe('47:37:E6:35:30:D7:EA:91:39:2B:51:4E:34:55:DB:E2:2E:A1:D3:0B')
    })

    it('normalizes compact hex', () => {
      expect(formatSerialNumberHex('4737E63530D7EA91392B514E3455DBE22EA1D30B'))
        .toBe('47:37:E6:35:30:D7:EA:91:39:2B:51:4E:34:55:DB:E2:2E:A1:D3:0B')
    })

    it('normalizes colon-separated hex', () => {
      expect(formatSerialNumberHex('47:37:e6:35:30:d7:ea:91:39:2b:51:4e:34:55:db:e2:2e:a1:d3:0b'))
        .toBe('47:37:E6:35:30:D7:EA:91:39:2B:51:4E:34:55:DB:E2:2E:A1:D3:0B')
    })

    it('returns null for empty or invalid input', () => {
      expect(formatSerialNumberHex(null)).toBeNull()
      expect(formatSerialNumberHex('')).toBeNull()
      expect(formatSerialNumberHex('not-a-serial')).toBeNull()
    })
  })

  describe('formatDate', () => {
    it('formats valid date', () => {
      const result = formatDate('2026-02-06T12:00:00Z')
      // Locale-agnostic: just check it contains 2026 and 6
      expect(result).toContain('2026')
      expect(result).toMatch(/6/)
    })

    it('returns dash for null', () => {
      expect(formatDate(null)).toBe('-')
    })

    it('returns dash for undefined', () => {
      expect(formatDate(undefined)).toBe('-')
    })

    it('returns dash for empty string', () => {
      expect(formatDate('')).toBe('-')
    })

    it('handles invalid date string', () => {
      // Invalid dates may return 'Invalid Date' or '-' depending on browser
      const result = formatDate('not-a-date')
      expect(['Invalid Date', '-']).toContain(result)
    })

    it('shows or hides the time for one call, whatever the preference says', () => {
      const day = formatDate('2026-02-06T12:34:00Z', { time: false })
      const exact = formatDate('2026-02-06T12:34:00Z', { time: true })
      expect(day).not.toMatch(/34/)
      expect(exact).toMatch(/34/)
      expect(exact.startsWith(day.slice(0, 6))).toBe(true)
      // Left out, the preference decides, as before
      setShowTime(false)
      expect(formatDate('2026-02-06T12:34:00Z')).toBe(day)
      setShowTime(true)
      expect(formatDate('2026-02-06T12:34:00Z')).toBe(exact)
    })
  })

  describe('exportToCSV', () => {
    let mockLink
    let mockClick

    beforeEach(() => {
      mockClick = vi.fn()
      mockLink = {
        href: '',
        download: '',
        click: mockClick
      }
      vi.spyOn(document, 'createElement').mockReturnValue(mockLink)
      vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:url')
      vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    })

    it('does nothing for empty data', () => {
      exportToCSV([], [{ key: 'name', header: 'Name' }])
      expect(mockClick).not.toHaveBeenCalled()
    })

    it('does nothing for null data', () => {
      exportToCSV(null, [{ key: 'name', header: 'Name' }])
      expect(mockClick).not.toHaveBeenCalled()
    })

    it('creates and downloads CSV', () => {
      const data = [{ name: 'Test', value: 123 }]
      const columns = [
        { key: 'name', header: 'Name' },
        { key: 'value', header: 'Value' }
      ]
      exportToCSV(data, columns, 'test-export')
      
      expect(mockClick).toHaveBeenCalled()
      expect(mockLink.download).toMatch(/test-export-.*\.csv/)
    })

    it('escapes values with commas', () => {
      const data = [{ name: 'Test, with comma' }]
      const columns = [{ key: 'name', header: 'Name' }]
      exportToCSV(data, columns)
      expect(mockClick).toHaveBeenCalled()
    })

    it('handles null values in data', () => {
      const data = [{ name: null, value: undefined }]
      const columns = [
        { key: 'name', header: 'Name' },
        { key: 'value', header: 'Value' }
      ]
      exportToCSV(data, columns)
      expect(mockClick).toHaveBeenCalled()
    })

    it('uses accessor function when provided', () => {
      const data = [{ nested: { value: 'test' } }]
      const columns = [
        { key: 'nested', header: 'Value', accessor: (row) => row.nested.value }
      ]
      exportToCSV(data, columns)
      expect(mockClick).toHaveBeenCalled()
    })

    it('puts a quote before a text a spreadsheet would run as a formula, and keeps numbers', () => {
      const data = [{ a: '=HYPERLINK("x")', b: -3, c: '@SUM(A1)', d: '+1', e: '\tcmd', f: '-x', g: 'a=b' }]
      const columns = ['a', 'b', 'c', 'd', 'e', 'f', 'g'].map((key) => ({ key, header: key.toUpperCase() }))
      columns.push({ key: 'h', header: 'H', accessor: () => '\rcmd' })
      const written = []
      vi.stubGlobal('Blob', class { constructor(parts) { written.push(parts.join('')) } })
      try {
        exportToCSV(data, columns)
      } finally {
        vi.unstubAllGlobals()
      }
      expect(written[0]).toBe('A,B,C,D,E,F,G,H\n"\'=HYPERLINK(""x"")",-3,\'@SUM(A1),\'+1,\'\tcmd,\'-x,a=b,"\'\rcmd"')
    })

    it('also quotes a line break and the full-width signs in front (OWASP CSV Injection)', () => {
      const data = [{ a: '\n=SUM(A1)', b: '\uff1dSUM(A1)', c: '\uff0b1', d: '\uff0d1', e: '\uff20SUM(A1)' }]
      const columns = ['a', 'b', 'c', 'd', 'e'].map((key) => ({ key, header: key.toUpperCase() }))
      const written = []
      vi.stubGlobal('Blob', class { constructor(parts) { written.push(parts.join('')) } })
      try {
        exportToCSV(data, columns)
      } finally {
        vi.unstubAllGlobals()
      }
      expect(written[0]).toBe('A,B,C,D,E\n"\'\n=SUM(A1)",\'\uff1dSUM(A1),\'\uff0b1,\'\uff0d1,\'\uff20SUM(A1)')
    })
  })

  describe('exportToJSON', () => {
    let mockLink
    let mockClick

    beforeEach(() => {
      mockClick = vi.fn()
      mockLink = {
        href: '',
        download: '',
        click: mockClick
      }
      vi.spyOn(document, 'createElement').mockReturnValue(mockLink)
      vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:url')
      vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    })

    it('does nothing for empty data', () => {
      exportToJSON([])
      expect(mockClick).not.toHaveBeenCalled()
    })

    it('does nothing for null data', () => {
      exportToJSON(null)
      expect(mockClick).not.toHaveBeenCalled()
    })

    it('creates and downloads JSON', () => {
      const data = [{ name: 'Test' }]
      exportToJSON(data, 'test-export')
      
      expect(mockClick).toHaveBeenCalled()
      expect(mockLink.download).toMatch(/test-export-.*\.json/)
    })
  })

  describe('certificateNames', () => {
    it('names a certificate by its CN with a different description as subtitle', () => {
      expect(certificateNames({ common_name: 'host.example.com', descr: 'Renamed' }))
        .toEqual({ name: 'host.example.com', subtitle: 'Renamed' })
      expect(certificateLabel({ common_name: 'host.example.com', descr: 'Renamed' })).toBe('host.example.com · Renamed')
    })

    it('does not repeat a description equal to the CN', () => {
      expect(certificateNames({ common_name: 'a.example.com', descr: 'a.example.com' }))
        .toEqual({ name: 'a.example.com', subtitle: null })
    })

    it('falls back to the description, then to nothing', () => {
      expect(certificateNames({ common_name: '', descr: 'Device key' })).toEqual({ name: 'Device key', subtitle: null })
      expect(certificateLabel({})).toBe('')
      expect(certificateLabel(null)).toBe('')
    })
  })
})
