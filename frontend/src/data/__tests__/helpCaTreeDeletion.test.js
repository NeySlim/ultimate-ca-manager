/**
 * The help on deleting a CA with what it issued (#490), in its five languages: the top CA is
 * revoked at its parent before the deletion, never after (its record is gone by then).
 */
import { describe, it, expect } from 'vitest'
import { helpGuides } from '../helpGuides'

const BEFORE = { en: 'before deleting', fr: 'avant de supprimer', es: 'antes de eliminar', ru: 'до удаления', zh: '在删除之前' }

describe('CA tree deletion help', () => {
  it.each(Object.keys(BEFORE))('in %s, says to revoke the top CA before deleting', async (lang) => {
    const text = lang === 'en' ? helpGuides.cas.content : (await import(`../help/${lang}/cas.js`)).default.helpGuides.content
    const para = text.split('\n').find((line) => line.includes('delete:certificates'))
    expect(para).toBeDefined()
    expect(para).toContain(BEFORE[lang])
  })

  const CABF = { en: 'revoked first', fr: 'révoqués d’abord', es: 'se revocan primero', ru: 'сначала отзываются', zh: '先被吊销' }

  it.each(Object.keys(CABF))('in %s, says the certificates of a CA in CA/Browser Forum mode are revoked first', async (lang) => {
    const text = lang === 'en' ? helpGuides.cas.content : (await import(`../help/${lang}/cas.js`)).default.helpGuides.content
    const para = text.split('\n').find((line) => line.includes('delete:certificates'))
    expect(para).toContain('CA/Browser Forum')
    expect(para).toContain(CABF[lang])
  })

  const RIGHTS = { en: 'except for an administrator', fr: 'sauf pour un administrateur', es: 'salvo para un administrador',
    ru: 'кроме как для администратора', zh: '管理员除外' }

  it.each(Object.keys(RIGHTS))('in %s, says those revocations need write:certificates and pass the policies', async (lang) => {
    const text = lang === 'en' ? helpGuides.cas.content : (await import(`../help/${lang}/cas.js`)).default.helpGuides.content
    const para = text.split('\n').find((line) => line.includes('delete:certificates'))
    expect(para).toContain('write:certificates')
    expect(para).toContain(RIGHTS[lang])
  })
})
