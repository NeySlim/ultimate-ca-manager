/**
 * The FIPS readiness remedies of the three Kerberos detectors send Windows clients to the
 * Certificate policy and no longer promise Kerberos on RHEL without its condition.
 */
import { describe, it, expect } from 'vitest'
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

const dir = join(__dirname, '..', 'locales')
const URL_PATH = '/ADPolicyProvider_CEP_Certificate/service.svc'
const KEYS = ['msca_winrm_ntlm', 'msca_kerberos_outside_fips', 'kerberos_acceptor_outside_fips']
const files = readdirSync(dir).filter((f) => f.endsWith('.json'))

describe('Kerberos FIPS remedies', () => {
  it.each(files)('%s: names the Certificate policy URL and the RHEL condition', (file) => {
    const checks = JSON.parse(readFileSync(join(dir, file), 'utf8')).settings.fipsPreflight.checks
    for (const key of KEYS) {
      const remedy = checks[key].remedy
      expect(remedy, `${file} ${key}`).toContain(URL_PATH)
      expect(remedy, `${file} ${key}`).toContain('FIPS:AD-SUPPORT')
      expect(remedy, `${file} ${key}`).not.toContain('Certificate binding')
    }
  })
})

describe('KRB5KDF warnings', () => {
  it.each(files)('%s: send clients to the Certificate policy URL', (file) => {
    const checks = JSON.parse(readFileSync(join(dir, file), 'utf8')).settings.fipsPreflight.checks
    for (const key of ['kerberos_krb5kdf_not_approved', 'kerberos_krb5kdf_default_provider', 'kerberos_krb5kdf_unjudged']) {
      expect(checks[key].remedy, `${file} ${key}`).toContain(URL_PATH)
      expect(checks[key].remedy, `${file} ${key}`).not.toContain('Certificate binding')
    }
  })

  it.each(files)('%s: KRB5KDF outside the module names RHEL and no variable', (file) => {
    const { title, remedy } = JSON.parse(readFileSync(join(dir, file), 'utf8'))
      .settings.fipsPreflight.checks.kerberos_krb5kdf_default_provider
    expect(title, file).toContain('FIPS:AD-SUPPORT')
    expect(title + remedy, file).not.toContain('UCM_FIPS_ALLOW_KRB5KDF')
    const notApproved = JSON.parse(readFileSync(join(dir, file), 'utf8'))
      .settings.fipsPreflight.checks.kerberos_krb5kdf_not_approved.remedy
    expect(notApproved, file).not.toContain('FIPS:AD-SUPPORT')
  })
})
