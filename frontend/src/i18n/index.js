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
export const loaders = {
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

export const LANGUAGE_LOAD_TIMEOUT_MS = 5000

/** Loads a language's strings (no-op if known, bundled or unsupported); false when the fetch failed. */
export async function loadLanguage(code) {
  const base = String(code || '').split('-')[0]
  if (!loaders[base] || i18n.hasResourceBundle(base, 'translation')) return true
  let timer
  let late = false
  const loading = loaders[base]()
  try {
    // A file that never answers must not hold the first render: give up and show English
    const mod = await Promise.race([
      loading,
      new Promise((_, reject) => {
        timer = setTimeout(() => { late = true; reject(new Error('timeout')) }, LANGUAGE_LOAD_TIMEOUT_MS)
      }),
    ])
    i18n.addResourceBundle(base, 'translation', mod.default || mod, true, true)
    return true
  } catch (err) {
    // A file that arrives after the wait is applied if its language is still the one chosen
    if (late) loading.then((mod) => applyLate(base, mod)).catch(() => {})
    console.warn(`i18n: could not load language "${base}", showing English`, err)
    return false
  } finally {
    clearTimeout(timer)
  }
}

i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    resources: { en: { translation: en } },
    fallbackLng: 'en',
    // An empty string is a translation that shows nothing (ja leaves out a part of some sentences)
    returnEmptyString: true,
    interpolation: {
      escapeValue: false,
    },
    detection: {
      order: ['localStorage', 'navigator'],
      caches: ['localStorage'],
    },
  })

// A switch waits for the strings, so no raw key shows; a failed load leaves the English fallback.
// Only the latest request is applied: one whose strings arrive after a later one's is dropped.
const switchLanguage = i18n.changeLanguage.bind(i18n)
let latestRequest = 0
let latestLanguage = null
const baseOf = (lng) => String(lng || '').split('-')[0]

function applyLate(base, mod) {
  if (!i18n.hasResourceBundle(base, 'translation')) i18n.addResourceBundle(base, 'translation', mod.default || mod, true, true)
  // languageChanged re-renders the interface in the strings that just arrived
  if (baseOf(latestLanguage) === base && baseOf(i18n.language) === base) switchLanguage(i18n.language)
}

i18n.changeLanguage = async (lng, callback) => {
  const request = ++latestRequest
  latestLanguage = lng
  await loadLanguage(lng)
  if (request !== latestRequest) {
    const t = (...args) => i18n.t(...args)
    callback?.(null, t)
    return t
  }
  return switchLanguage(lng, callback)
}

/** Resolves once the detected (stored) language is loaded and applied: await before the first render. */
export const i18nReady = i18n.changeLanguage(i18n.language).catch(() => {})

export default i18n
