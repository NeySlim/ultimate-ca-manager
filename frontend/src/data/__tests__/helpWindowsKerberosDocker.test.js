/**
 * The Kerberos binding of Windows enrollment works in the Docker images, except in FIPS mode,
 * where their Kerberos library does its own cryptography; a RHEL package in FIPS mode allows it.
 * Each help language says so in the Windows enrollment item of the Settings page.
 */
import fs from 'fs'
import path from 'path'
import { describe, it, expect } from 'vitest'
import { helpContent } from '../helpContent'
import { helpGuides } from '../helpGuides'
import es from '../help/es/settings'
import fr from '../help/fr/settings'
import ru from '../help/ru/settings'
import zh from '../help/zh/settings'

describe('the Windows enrollment help on Kerberos in Docker', () => {
  it.each([
    ['en', helpContent.settings],
    ['es', es.helpContent],
    ['fr', fr.helpContent],
    ['ru', ru.helpContent],
    ['zh', zh.helpContent],
  ])('%s: works in the image, refused there in FIPS mode, allowed on RHEL', (lang, content) => {
    const items = content.sections.flatMap((s) => s.items || [])
    const found = items.filter((i) => /Kerberos/.test(i.label) && /Docker/.test(i.label))
    expect(found, lang).toHaveLength(1)
    const [item] = found
    expect(item.label, lang).not.toMatch(/v2\.\d+/)
    for (const word of ['Docker', 'FIPS', 'RHEL', 'FIPS:AD-SUPPORT']) expect(item.text, lang).toContain(word)
    expect(item.text, lang).toContain('/ADPolicyProvider_CEP_Certificate/service.svc')
    expect(item.text, lang).not.toContain('—')
    // RHEL runs KRB5KDF outside the module: said, and no variable is needed for it
    expect(item.text, lang).toContain('KRB5KDF')
    expect(item.text, lang).not.toContain('UCM_FIPS_ALLOW_KRB5KDF')
    if (lang === 'fr') expect(item.text).toContain('stratégie d’inscription Certificat')
  })
})

// The library check requires both modules of pyspnego[kerberos]; the help names both
describe('the Windows enrollment help on the Kerberos library', () => {
  const ADMIN_GUIDE = fs.readFileSync(path.resolve(__dirname, '../../../../docs/ADMIN_GUIDE.md'), 'utf8')
  it.each([
    ['en', helpGuides.settings], ['es', es.helpGuides], ['fr', fr.helpGuides], ['ru', ru.helpGuides], ['zh', zh.helpGuides],
  ])('%s: the warning names gssapi and krb5 from pyspnego[kerberos]', (lang, guide) => {
    const text = typeof guide === 'string' ? guide : guide.content
    const warning = text.split('\n\n').filter((p) => p.startsWith('> ⚠ Kerberos'))
    expect(warning, lang).toHaveLength(1)
    for (const word of ['`gssapi`', '`krb5`', 'pyspnego[kerberos]']) expect(warning[0], lang).toContain(word)
  })

  it('the admin guide says the warning clears once gssapi and krb5 import', () => {
    const line = ADMIN_GUIDE.split('\n').find((l) => l.startsWith('Once installed,'))
    expect(line).toContain('`krb5`')
  })
})
