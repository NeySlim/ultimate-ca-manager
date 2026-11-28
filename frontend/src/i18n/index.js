import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import LanguageDetector from 'i18next-browser-languagedetector'

import en from './locales/en.json'

export const languages = [
  { code: 'en', name: 'English', flag: '🇬🇧' },
  { code: 'fr', name: 'Français', flag: '🇫🇷' },
  { code: 'de', name: 'Deutsch', flag: '🇩🇪' },
  { code: 'es', name: 'Español', flag: '🇪🇸' },
  { code: 'it', name: 'Italiano', flag: '🇮🇹' },
  { code: 'pt', name: 'Português', flag: '🇧🇷' },
  { code: 'uk', name: 'Українська', flag: '🇺🇦' },
  { code: 'ru', name: 'Русский', flag: '🇷🇺' },
  { code: 'zh', name: '中文', flag: '🇨🇳' },
  { code: 'ja', name: '日本語', flag: '🇯🇵' },
]

// The page's lang attribute names the language shown (screen readers, spelling, hyphenation):
// an unsupported request (ko, nl-NL) resolves to the fallback, which is what the page reads
i18n.on('languageChanged', (lng) => {
  const shown = i18n.resolvedLanguage || lng
  if (typeof document !== 'undefined' && shown) document.documentElement.lang = shown
})

// English is the bundled fallback; every other language is fetched when first asked for
const loaders = {
  fr: () => import('./locales/fr.json'),
  de: () => import('./locales/de.json'),
  es: () => import('./locales/es.json'),
  it: () => import('./locales/it.json'),
  pt: () => import('./locales/pt.json'),
  uk: () => import('./locales/uk.json'),
  ru: () => import('./locales/ru.json'),
  zh: () => import('./locales/zh.json'),
  ja: () => import('./locales/ja.json'),
}

/** Loads a language's strings (no-op if known, bundled or unsupported); false when the fetch failed. */
export async function loadLanguage(code) {
  const base = String(code || '').split('-')[0]
  if (!loaders[base] || i18n.hasResourceBundle(base, 'translation')) return true
  try {
    const mod = await loaders[base]()
    i18n.addResourceBundle(base, 'translation', mod.default || mod, true, true)
    return true
  } catch (err) {
    console.warn(`i18n: could not load language "${base}", showing English`, err)
    return false
  }
}

i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    resources: { en: { translation: en } },
    fallbackLng: 'en',
    interpolation: {
      escapeValue: false,
    },
    detection: {
      order: ['localStorage', 'navigator'],
      caches: ['localStorage'],
    },
  })

// A switch waits for the strings, so no raw key shows; a failed load leaves the English fallback
const switchLanguage = i18n.changeLanguage.bind(i18n)
i18n.changeLanguage = async (lng, callback) => {
  await loadLanguage(lng)
  return switchLanguage(lng, callback)
}

/** Resolves once the detected (stored) language is loaded and applied: await before the first render. */
export const i18nReady = loadLanguage(i18n.language).then(() => switchLanguage(i18n.language)).catch(() => {})

export default i18n
