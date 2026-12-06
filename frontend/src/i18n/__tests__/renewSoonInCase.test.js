/** ru and uk: the duration is read in the nominative (time.long), so no preposition governs its case (#477). */
import { describe, expect, it } from 'vitest'

describe('inspector.cert.renewSoonIn', () => {
  it.each(['ru', 'uk'])('%s puts the duration after a colon, not after в течение / протягом', async (lang) => {
    const text = (await import(`../locales/${lang}.json`)).default.inspector.cert.renewSoonIn
    expect(text).not.toMatch(/в течение \{\{duration\}\}|протягом \{\{duration\}\}/)
    expect(text).toMatch(/: [^{]*\{\{duration\}\}\.$/)
  })
})
