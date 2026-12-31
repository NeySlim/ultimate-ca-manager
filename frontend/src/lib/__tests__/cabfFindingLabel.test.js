import { describe, expect, it } from 'vitest'
import i18next from 'i18next'
import en from '../../i18n/locales/en.json'
import fr from '../../i18n/locales/fr.json'
import { findingLabel } from '../cabf'

const i18n = i18next.createInstance()
i18n.init({ lng: 'fr', fallbackLng: 'en', resources: { en: { translation: en }, fr: { translation: fr } },
  interpolation: { escapeValue: false } })
const t = i18n.t.bind(i18n)

describe('findingLabel: a code of UCM in the language of the interface', () => {
  it('words the code with the values the server named', () => {
    expect(findingLabel({ code: 'cabf.cdp_not_http', message: 'CRL distribution point https://x/a.crl is not http',
      params: { url: 'https://x/a.crl' } }, t)).toBe('Le point de distribution de CRL https://x/a.crl n’est pas en http')
  })

  it('takes the wording of a variant', () => {
    expect(findingLabel({ code: 'cabf.certificate_hold', message: '2 certificate(s) on hold',
      params: { variant: 'held', count: 2 } }, t)).toMatch(/^Certificats suspendus \(certificateHold\) : 2\./)
  })

  it('words a CAA refusal and an invalid name with the reason the server gave', () => {
    expect(findingLabel({ code: 'cabf.caa', message: 'www.example.com: lookup timed out',
      params: { name: 'www.example.com', reason: 'lookup timed out' } }, t))
      .toBe('www.example.com : ses enregistrements CAA ne nomment pas cette AC, ou leur recherche a échoué '
        + '(lookup timed out)')
    expect(findingLabel({ code: 'cabf.invalid_dns_name', message: 'a_b.example: bad label',
      params: { name: 'a_b.example', reason: 'bad label' } }, t))
      .toBe('a_b.example n’est pas un nom DNS valide (bad label)')
  })

  it('shows the diagnosis the server gave beside the translated sentence', () => {
    const detail = 'sha256_modulus_2048.csv has SHA-256 x, not y'
    expect(findingLabel({ code: 'cabf.weak_key_list_unavailable', message: detail,
      params: { variant: 'detail', detail } }, t)).toMatch(/^Les listes de clés faibles Debian .*Cause\s: sha256_modulus/)
    expect(findingLabel({ code: 'cabf.weak_key_list_unavailable', message: 'the lists cannot be read' }, t))
      .toMatch(/^Les listes de clés faibles Debian .*administration\)$/)
    expect(findingLabel({ code: 'cabf.lint_failed', message: 'the certificate could not be linted: boom',
      params: { detail: 'boom' } }, t)).toBe('Le linter (pkilint) n’a pas pu le contrôler : rien n’est signé sans '
      + 'contrôle. Cause : boom')
  })

  it('keeps the server message for an unknown code, or a wording whose values are missing', () => {
    expect(findingLabel({ code: 'cabf.something_new', message: 'a new rule' }, t)).toBe('a new rule')
    expect(findingLabel({ code: 'cabf.cdp_not_http', message: 'CRL distribution point x is not http' }, t))
      .toBe('CRL distribution point x is not http')
  })
})

describe('findingLabel: a finding of pkilint', () => {
  it('names pkilint, then its message', () => {
    expect(findingLabel({ code: 'cabf.serverauth.x', message: 'cabf.serverauth.x: Attribute too long' }, t))
      .toBe('Contrôle pkilint : Attribute too long')
  })

  it('derives a phrase from a code without message, never the code alone', () => {
    expect(findingLabel({ code: 'cabf.serverauth.ca.country_attribute_absent',
      message: 'cabf.serverauth.ca.country_attribute_absent' }, t)).toBe('Contrôle pkilint : country attribute absent')
  })

  it('rewords the validity periods pkilint gives as durations', () => {
    expect(findingLabel({ code: 'cabf.serverauth.root_validity_period_too_short',
      message: 'cabf.serverauth.root_validity_period_too_short: Validity period of 1825 days, 0:15:01 is below '
        + 'minimum value of relativedelta(days=+2922)' }, t))
      .toBe('Contrôle pkilint : un certificat d’AC racine est valide au moins 8 ans (2922 jours), celui-ci 1825 jours')
    expect(findingLabel({ code: 'cabf.serverauth.certificate_validity_period_exceeds_200_days',
      message: 'cabf.serverauth.certificate_validity_period_exceeds_200_days: Validity period of 365 days, 0:15:01 '
        + 'exceeds maximum value of 200 days, 0:00:00' }, t))
      .toBe('Contrôle pkilint : un certificat de ce type est valide au plus 200 jours, celui-ci 365 jours')
  })
})

describe('the wordings of the codes (10 locales)', () => {
  const holes = (text) => [...String(text).matchAll(/{{(\w+)}}/g)].map((m) => m[1]).sort()
  const locales = import.meta.glob('../../i18n/locales/*.json', { eager: true, import: 'default' })
  for (const [path, tree] of Object.entries(locales)) {
    it(`${path.split('/').pop()}: every wording of en, with the same values`, () => {
      for (const group of ['codes', 'pkilint']) {
        for (const [key, text] of Object.entries(en.cabf[group])) {
          expect(String(tree.cabf[group][key] || '').trim(), `${group}.${key}`).not.toBe('')
          expect(holes(tree.cabf[group][key]), `${group}.${key}`).toEqual(holes(text))
        }
      }
    })
  }
})
