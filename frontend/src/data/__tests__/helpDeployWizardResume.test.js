/**
 * Paramètres › Déploiement: the help promises the assistant's resumption only while the page stays
 * open (its progress is held by the page), and says that opened there again it starts at step 1.
 */
import { describe, it, expect } from 'vitest'
import { helpContent } from '../helpContent'

const assistantItem = (page) => JSON.stringify(page).match(/"text":"[^"]*(?:four-step|quatre étapes|четырёх шагов|cuatro pasos|四步)[^"]*"/)?.[0]

describe('help of the deployment assistant in the settings', () => {
  it.each([
    ['en', /while the page stays open/, /step 1/],
    ['fr', /tant que la page reste ouverte/, /étape 1/],
    ['ru', /пока страница открыта/, /шага 1/],
    ['zh', /只要页面保持打开/, /第 1 步/],
    ['es', /mientras la página siga abierta/, /paso 1/],
  ])('%s bounds the resumption to the open page', async (lang, open, restart) => {
    const page = lang === 'en' ? helpContent.settings : (await import(`../help/${lang}/settings.js`)).default
    const text = assistantItem(page)
    expect(text, lang).toBeTruthy()
    expect(text).toMatch(open)
    expect(text).toMatch(restart)
  })
})
