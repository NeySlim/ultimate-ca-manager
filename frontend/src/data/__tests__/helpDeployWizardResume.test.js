/**
 * Paramètres › Déploiement: the help promises the assistant's resumption only while its tab stays
 * shown (the section holds its progress), and says that once the tab is left it starts at step 1.
 */
import { describe, it, expect } from 'vitest'
import { helpContent } from '../helpContent'

const assistantItem = (page) => JSON.stringify(page).match(/"text":"[^"]*(?:four-step|quatre étapes|четырёх шагов|cuatro pasos|四步)[^"]*"/)?.[0]

describe('help of the deployment assistant in the settings', () => {
  it.each([
    ['en', /as long as you stay on this tab/, /step 1/],
    ['fr', /tant que vous restez sur cet onglet/, /étape 1/],
    ['ru', /пока вы остаётесь на этой вкладке/, /шага 1/],
    ['zh', /只要停留在此标签页/, /第 1 步/],
    ['es', /mientras permanezca en esta pestaña/, /paso 1/],
  ])('%s bounds the resumption to the open tab', async (lang, open, restart) => {
    const page = lang === 'en' ? helpContent.settings : (await import(`../help/${lang}/settings.js`)).default
    const text = assistantItem(page)
    expect(text, lang).toBeTruthy()
    expect(text).toMatch(open)
    expect(text).toMatch(restart)
  })
})
