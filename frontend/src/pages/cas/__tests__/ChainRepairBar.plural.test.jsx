/**
 * #475: the strip's figures agree with their number in each language: one orphan, one CA and one
 * certificate in the singular, the Russian few and many forms, never « 1 orphans ».
 */
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import i18next from 'i18next'
import en from '../../../i18n/locales/en.json'
import fr from '../../../i18n/locales/fr.json'
import ru from '../../../i18n/locales/ru.json'
import { ChainRepairBar } from '../ChainRepairBar'

const i18n = i18next.createInstance()
await i18n.init({ lng: 'en', fallbackLng: 'en', resources: { en: { translation: en }, fr: { translation: fr }, ru: { translation: ru } } })

const figures = (lng, stats) => {
  render(<ChainRepairBar data={{ task: {}, stats, stats_at: '2026-12-08T07:00:00Z' }} running={false} onRun={() => {}}
    canRunRepair t={i18n.getFixedT(lng)} locale={lng} />)
  return screen.getByTestId('chain-repair').querySelector('.ca-repair-figures').textContent
}

describe('ChainRepairBar plurals', () => {
  it('one of each reads in the singular', () => {
    expect(figures('en', { total_cas: 1, total_certs: 1, orphan_cas: 1 })).toContain('1 CA, 1 certificate1 orphan CA')
  })

  it('several read in the plural', () => {
    expect(figures('en', { total_cas: 3, total_certs: 2, orphan_cas: 2 })).toContain('3 CAs, 2 certificates2 orphan CAs')
  })

  it('French: one orphan CA, one certificate', () => {
    expect(figures('fr', { total_cas: 1, total_certs: 1, orphan_cas: 1 })).toContain('1 AC, 1 certificat1 AC orpheline')
    document.body.innerHTML = ''
    expect(figures('fr', { total_cas: 2, total_certs: 2, orphan_cas: 2 })).toContain('2 AC, 2 certificats2 AC orphelines')
  })

  it('Russian: the one, few and many forms', () => {
    expect(figures('ru', { total_cas: 1, total_certs: 1, orphan_cas: 1 })).toContain('1 сертификат')
    document.body.innerHTML = ''
    expect(figures('ru', { total_cas: 3, total_certs: 3, orphan_cas: 1 })).toContain('3 сертификата')
    document.body.innerHTML = ''
    expect(figures('ru', { total_cas: 5, total_certs: 5, orphan_cas: 1 })).toContain('5 сертификатов')
  })
})
