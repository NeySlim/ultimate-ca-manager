/** The shell counters pluralise in every locale instead of printing "1 certificates". */
import { describe, it, expect } from 'vitest'
import i18next from 'i18next'
import en from '../../../i18n/locales/en.json'
import fr from '../../../i18n/locales/fr.json'
import uk from '../../../i18n/locales/uk.json'

const make = async (lng, shell) => {
  const i = i18next.createInstance()
  await i.init({ lng, fallbackLng: false, resources: { [lng]: { translation: { shell } } }, interpolation: { escapeValue: false } })
  return i.t
}

describe('shell counters', () => {
  it('english uses the singular for one', async () => {
    const t = await make('en', en.shell)
    expect(t('shell.count.renewals', { count: 1 })).toBe('1 certificate to renew')
    expect(t('shell.count.renewals', { count: 2 })).toBe('2 certificates to renew')
    expect(t('shell.count.approvals', { count: 1 })).toBe('1 request to decide')
    expect(t('shell.count.approvals', { count: 2 })).toBe('2 requests to decide')
    expect(t('shell.haNodes', { count: 1 })).toBe('1 node · up to date')
    expect(t('shell.haNodes', { count: 3 })).toBe('3 nodes · all up to date')
    expect(t('shell.haLate', { count: 1 })).toBe('1 node late')
    expect(t('shell.haLate', { count: 2 })).toBe('2 nodes late')
  })

  it('french is translated and agrees in number', async () => {
    const t = await make('fr', fr.shell)
    expect(t('shell.haNodes', { count: 1 })).toBe('1 nœud · à jour')
    expect(t('shell.haNodes', { count: 3 })).toBe('3 nœuds · tous à jour')
    expect(t('shell.haLate', { count: 2 })).toBe('2 nœuds en retard')
    expect(t('shell.count.renewals', { count: 1 })).toBe('1 certificat à renouveler')
    expect(t('shell.count.approvals', { count: 2 })).toBe('2 demandes à trancher')
  })

  it('ukrainian carries the few and many forms for every counter', () => {
    for (const [at, k] of [[uk.shell.count, 'renewals'], [uk.shell.count, 'approvals'], [uk.shell, 'haNodes'], [uk.shell, 'haLate']]) {
      for (const f of ['one', 'few', 'many', 'other']) expect(at[`${k}_${f}`]).toBeTruthy()
    }
  })
})
