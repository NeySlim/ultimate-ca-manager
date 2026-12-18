/**
 * The read:cas cell of a role or group says « included in write:cas » in the reader's language,
 * keeps the permission placeholder and names CAs with the word the locale already uses.
 */
import { describe, it, expect } from 'vitest'
import en from '../locales/en.json'
import fr from '../locales/fr.json'
import de from '../locales/de.json'
import es from '../locales/es.json'
import it_ from '../locales/it.json'
import ja from '../locales/ja.json'
import pt from '../locales/pt.json'
import ru from '../locales/ru.json'
import uk from '../locales/uk.json'
import zh from '../locales/zh.json'

const LOCALES = { fr, de, es, it: it_, ja, pt, ru, uk, zh }

describe('rbac.scope.includedIn', () => {
  it.each(Object.entries(LOCALES))('is translated in %s', (_code, locale) => {
    const text = locale.rbac.scope.includedIn
    expect(text).not.toBe(en.rbac.scope.includedIn)
    expect(text).toContain('{{permission}}')
    expect(text).toContain(locale.rbac.scope.cell)
  })
})
