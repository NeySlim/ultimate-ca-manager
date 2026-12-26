/** The guide's search finds every chapter by the name the interface gives it, and by its former one, in each language. */
import { describe, expect, it } from 'vitest'
import { GUIDE_CHAPTERS, guideNameKeys } from '../../../navigation/guide'
import { helpLanguage, loadEnglishHelp } from '../../../data/helpData'
import { loadGuideIndex } from '../guideIndex'
import { chapterSections, indexEntries, queryTerms, searchIndex } from '../search'

const LOCALES = import.meta.glob('../../../i18n/locales/*.json', { eager: true, import: 'default' })
const languages = Object.entries(LOCALES).map(([path, texts]) => [path.match(/(\w+)\.json$/)[1], texts])
const at = (texts, key) => key.split('.').reduce((o, k) => o?.[k], texts)

describe('the guide searched by the name of a chapter', () => {
  it('in the ten languages', () => { expect(languages).toHaveLength(10) })

  it.each(languages)('%s', async (lang, texts) => {
    const index = await loadGuideIndex(helpLanguage(lang))
    const namesOf = (chapter) => guideNameKeys(chapter).map((key) => at(texts, key))
    for (const { key } of GUIDE_CHAPTERS) {
      for (const name of namesOf(key)) {
        expect(name, key).toBeTruthy()
        const found = searchIndex(index, queryTerms(name), namesOf)
        // Its opening, which bears the name; before the chapters that only speak of it
        const opening = found.findIndex((e) => e.chapter === key && e.head)
        expect(opening, `${key}: ${name}`).toBeGreaterThanOrEqual(0)
        const others = found.slice(0, opening).filter((e) => !namesOf(e.chapter).some((n) => queryTerms(name).every((w) => queryTerms(n).join(' ').includes(w))))
        expect(others.map((e) => e.chapter), `${key}: ${name}`).toEqual([])
      }
    }
  })

  it('by the title its help bears too', async () => {
    const { helpGuides, helpContent } = await loadEnglishHelp()
    const index = await loadGuideIndex(null)
    for (const { key } of GUIDE_CHAPTERS) {
      const title = key === 'navigation' ? helpContent.navigation.title : helpGuides[key].title
      expect(searchIndex(index, queryTerms(title)).some((e) => e.chapter === key), `${key}: ${title}`).toBe(true)
    }
  })

  it('even a chapter that opens on a heading, with no text of its own before it', () => {
    const index = indexEntries('tsa', 'TSA', chapterSections('tsa', 'TSA', '## Clients\nA client asks.', '## Clients\nA client asks.'))
    expect(searchIndex(index, ['tsa']).map((e) => e.id)).toEqual([null])
    expect(searchIndex(index, ['timestamping'], () => ['Timestamping']).map((e) => e.id)).toEqual([null])
  })
})
