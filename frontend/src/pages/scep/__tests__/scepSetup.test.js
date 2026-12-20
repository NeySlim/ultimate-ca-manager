/**
 * The rules of the SCEP setup the server applies too: a profile's name and address unique among the
 * others (the wizard's own profile aside), the address within the server's pattern, the root of a CA
 * climbed by parent_id, the templates a profile may bind, and the CA and template picked first.
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import {
  SLUG_PATTERN, slugifyName, uniqueSlug, uniqueProfileName, chainOf, rootOf, scepTemplateOptions,
  defaultScepCa, clientAuthTemplate, raOffered, challengeExpiresAt,
} from '../scepSetup'

const BACKEND = join(__dirname, '..', '..', '..', '..', '..', 'backend')

const PROFILES = [
  { id: 1, name: 'MDM', url_slug: 'mdm' },
  { id: 2, name: 'MDM (2)', url_slug: 'mdm-2' },
  { id: 3, name: 'Intune', url_slug: 'intune' },
]

describe('unique name and slug ignore the wizard\'s own profile', () => {
  it('suffixes a name another profile holds, not the one the wizard created', () => {
    expect(uniqueProfileName('MDM', PROFILES)).toBe('MDM (3)')
    expect(uniqueProfileName('Intune', PROFILES)).toBe('Intune (2)')
    expect(uniqueProfileName('Intune', PROFILES, 3)).toBe('Intune')
    expect(uniqueProfileName('Devices', PROFILES)).toBe('Devices')
  })

  it('suffixes an address another profile holds with -2, -3…, not the one the wizard created', () => {
    expect(uniqueSlug('mdm', PROFILES)).toBe('mdm-3')
    expect(uniqueSlug('intune', PROFILES)).toBe('intune-2')
    expect(uniqueSlug('intune', PROFILES, 3)).toBe('intune')
  })

  it('keeps a suffixed address within 64 characters, without a hyphen before the suffix', () => {
    const long = `${'a'.repeat(62)}-b`
    const slug = uniqueSlug(long, [{ id: 9, url_slug: long }])
    expect(slug).toHaveLength(64)
    expect(slug.endsWith('-2')).toBe(true)
    expect(SLUG_PATTERN.test(slug)).toBe(true)
  })
})

describe('slug matches the server regex', () => {
  it('is the pattern of backend/api/v2/scep.py', () => {
    const src = readFileSync(join(BACKEND, 'api', 'v2', 'scep.py'), 'utf8')
    const server = src.match(/_SLUG_REGEX = _re\.compile\(r'([^']+)'\)/)[1]
    expect(SLUG_PATTERN.source).toBe(server)
  })

  it('derives an address the pattern accepts from any name', () => {
    for (const name of ['Intune Windows', 'Équipements réseau', '  --Lab--  ', '设备', 'a'.repeat(80), 'x-'.repeat(40)]) {
      expect(SLUG_PATTERN.test(slugifyName(name)), name).toBe(true)
    }
    expect(slugifyName('Intune Windows')).toBe('intune-windows')
    expect(slugifyName('Équipements réseau')).toBe('equipements-reseau')
    expect(slugifyName('设备')).toBe('scep')
  })
})

describe('root of a CA by parent_id, unknown when outside UCM', () => {
  const CAS = [
    { id: 1, name: 'Root', is_root: true, parent_id: null },
    { id: 2, name: 'Policy', is_root: false, parent_id: 1 },
    { id: 3, name: 'Issuing', is_root: false, parent_id: 2 },
    { id: 4, name: 'Imported alone', is_root: false, parent_id: null },
    { id: 5, name: 'Loop A', is_root: false, parent_id: 6 },
    { id: 6, name: 'Loop B', is_root: false, parent_id: 5 },
  ]

  it('climbs to the root, the chain listed from the top', () => {
    expect(rootOf(CAS[2], CAS)).toEqual({ root: CAS[0], known: true })
    expect(chainOf(CAS[2], CAS)).toEqual({ chain: [CAS[0], CAS[1], CAS[2]], complete: true })
    expect(rootOf(CAS[0], CAS)).toEqual({ root: CAS[0], known: true })
  })

  it('is unknown for a CA whose parent UCM does not hold, and for a loop', () => {
    expect(rootOf(CAS[3], CAS)).toEqual({ root: null, known: false })
    expect(chainOf(CAS[3], CAS)).toEqual({ chain: [CAS[3]], complete: false })
    expect(rootOf(CAS[4], CAS).known).toBe(false)
    expect(rootOf(CAS[2], CAS.filter((c) => c.id !== 1)).known).toBe(false)
  })
})

describe('the templates and the CA picked first', () => {
  const TEMPLATES = [
    { id: 1, name: 'Web', template_type: 'web_server', is_active: true },
    { id: 2, name: 'Old', template_type: 'client_auth', is_active: false },
    { id: 3, name: 'Client Authentication', template_type: 'client_auth', is_active: true, is_system: true },
    { id: 4, name: 'Sub CA', template_type: 'ca', is_active: true },
  ]

  it('lists the active templates and the one already bound, never a CA template', () => {
    expect(scepTemplateOptions(TEMPLATES).map((t) => t.id)).toEqual([1, 3])
    expect(scepTemplateOptions(TEMPLATES, '2').map((t) => t.id)).toEqual([1, 2, 3])
    expect(scepTemplateOptions(TEMPLATES, 2).map((t) => t.id)).toEqual([1, 2, 3])
  })

  it('takes the active system client_auth template', () => {
    expect(clientAuthTemplate(scepTemplateOptions(TEMPLATES))?.id).toBe(3)
    expect(clientAuthTemplate(TEMPLATES.filter((t) => t.id !== 3))).toBeNull()
  })

  it('picks the saved SCEP CA when listed, else the first that is not a root, else the first', () => {
    const listed = [{ id: 1, is_root: true }, { id: 3, is_root: false }, { id: 7, is_root: false }]
    expect(defaultScepCa(listed, 7)?.id).toBe(7)
    expect(defaultScepCa(listed, 99)?.id).toBe(3)
    expect(defaultScepCa(listed, null)?.id).toBe(3)
    expect(defaultScepCa([{ id: 1, is_root: true }], null)?.id).toBe(1)
    expect(defaultScepCa([], null)).toBeNull()
  })

  it('offers the RA only for Intune on Windows alone with a CA that is not a root', () => {
    const issuing = { id: 3, is_root: false }
    expect(raOffered({ type: 'intune', platforms: { windows: true, ios: false }, ca: issuing })).toBe(true)
    expect(raOffered({ type: 'intune', platforms: { windows: true, ios: true }, ca: issuing })).toBe(false)
    expect(raOffered({ type: 'intune', platforms: { windows: true, ios: false }, ca: { id: 1, is_root: true } })).toBe(false)
    expect(raOffered({ type: 'mdm', platforms: { windows: true, ios: false }, ca: issuing })).toBe(false)
    expect(raOffered({ type: 'device', platforms: { windows: true, ios: false }, ca: issuing })).toBe(false)
    expect(raOffered({ type: 'intune', platforms: { windows: true, ios: false }, ca: null })).toBe(false)
  })

  it('dates a challenge\'s end from its creation and the global validity', () => {
    expect(challengeExpiresAt('2026-12-01T10:00:00Z', 24)?.toISOString()).toBe('2026-12-02T10:00:00.000Z')
    expect(challengeExpiresAt(null, 24)).toBeNull()
    expect(challengeExpiresAt('2026-12-01T10:00:00Z', undefined)).toBeNull()
  })
})
