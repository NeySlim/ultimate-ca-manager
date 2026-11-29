import { describe, it, expect, afterEach } from 'vitest'
import i18n from '../index'

// An empty translation renders nothing: it is neither the key nor the English text
describe('empty translations', () => {
  afterEach(async () => { await i18n.changeLanguage('en') })

  it('stay empty in English', async () => {
    await i18n.changeLanguage('en')
    expect(i18n.t('settings.publicEndpoints.statusSkip')).toBe('')
  })

  it('stay empty in a language that leaves a part out', async () => {
    await i18n.changeLanguage('ja')
    expect(i18n.t('auth.checkEmailDescBefore')).toBe('')
    expect(i18n.t('auth.checkEmailDescAfter')).not.toBe('')
  })
})
