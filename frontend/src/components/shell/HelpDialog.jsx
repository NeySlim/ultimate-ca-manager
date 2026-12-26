/**
 * The help of the current page in the mockup's help(): its wide modal(), the sections in a
 * .help-grid, Revenir à la console at the foot. The product keeps its two readings of a page
 * (Quick help, Guide) behind a segmented switch, the guide its search and its contents line, and
 * the toolbar above them the way to the whole guide in a new tab.
 */
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog } from '../atelier/AtelierDialog'
import { Toolbar, SearchField } from '../atelier/Toolbar'
import { ModalActions, Notice } from '../atelier/Form'
import { QuickHelp } from '../help/QuickHelp'
import { mergeHelpContent } from '../help/content'
import { guideHeadings, guideSections, renderMarkdown } from '../help/markdown'
import { Icon } from '../atelier/Icon'
import { useEnglishHelp } from '../../data/helpData'
import { HELP_TRANSLATED_LANGUAGES } from '../../data/helpLanguages'
import { loadHelpPage } from '../../data/helpLoader'
import { guideChapter, guideHref } from '../../navigation/guide'

const sectionCache = {}
// One translated page per language and page, loaded on demand; a superseded load never lands
function useHelpTranslation(lang, pageKey) {
  const [translation, setTranslation] = useState(null)
  const langKey = lang?.substring(0, 2)
  useEffect(() => {
    if (!pageKey || !HELP_TRANSLATED_LANGUAGES.includes(langKey)) {
      setTranslation(null)
      return
    }
    const cacheKey = `${langKey}/${pageKey}`
    if (sectionCache[cacheKey]) {
      setTranslation(sectionCache[cacheKey])
      return
    }
    setTranslation(null)
    let live = true
    loadHelpPage(langKey, pageKey)
      .then(mod => {
        sectionCache[cacheKey] = mod.default
        if (live) setTranslation(mod.default)
      })
      .catch(() => {})
    return () => { live = false }
  }, [langKey, pageKey])
  return translation
}

/** open: shown; pageKey: the entry of helpContent / helpGuides; returnTo: the id that takes the focus back. */
export function HelpDialog({ open, onClose, pageKey, returnTo }) {
  const { t, i18n } = useTranslation()
  const translation = useHelpTranslation(i18n.resolvedLanguage, open ? pageKey : null)
  // The English help is its own chunk, loaded at the first opening
  const english = useEnglishHelp(open)
  const defaultHelpData = english?.helpContent
  const defaultHelpGuides = english?.helpGuides
  // The guide's section last reached from the contents line, carried by Open in a new tab
  const [section, setSection] = useState(null)
  useEffect(() => { setSection(null) }, [pageKey, open])
  const langKey = i18n.resolvedLanguage?.substring(0, 2)
  const englishNotice = !!langKey && langKey !== 'en' && !HELP_TRANSLATED_LANGUAGES.includes(langKey)

  const quick = useMemo(() => {
    const en = pageKey ? defaultHelpData?.[pageKey] : null
    return en ? mergeHelpContent(en, translation?.helpContent) : null
  }, [pageKey, translation, defaultHelpData])

  const guide = useMemo(() => {
    const en = pageKey ? defaultHelpGuides?.[pageKey] : null
    if (!en) return null
    const tr = translation?.helpGuides
    return { ...en, title: tr?.title || en.title, content: tr?.content || en.content, english: en.content }
  }, [pageKey, translation, defaultHelpGuides])

  if (!open || (!quick && !guide)) return null
  // The page's name, as its chapter bears it in the guide
  const name = guideChapter(pageKey)?.labelKey
  return (
    <AtelierDialog title={name ? t(name) : quick?.title || guide?.title || t('common.help')} subtitle={quick?.subtitle || undefined}
      size="wide" onClose={onClose} returnTo={returnTo} testId="help-dialog">
      <HelpBody key={pageKey} pageKey={pageKey} quick={quick} guide={guide} englishNotice={englishNotice} onSection={setSection}
        guideLink={guideChapter(pageKey) ? guideHref(pageKey, section) : null} />
      <ModalActions>
        <button type="button" className="btn primary" data-action="close-modal" onClick={onClose}>{t('help.back')}</button>
      </ModalActions>
    </AtelierDialog>
  )
}

// guideLink: the page's chapter in the guide, with the section reached; null when the page has no chapter
function HelpBody({ pageKey, quick, guide, englishNotice, onSection, guideLink }) {
  const { t } = useTranslation()
  const [tab, setTab] = useState(guide ? 'guide' : 'quick')
  const [query, setQuery] = useState('')
  const both = !!quick && !!guide
  return (
    <>
      {englishNotice && <Notice>{t('help.englishOnlyNotice')}</Notice>}
      {(both || tab === 'guide' || guideLink) && (
        <Toolbar>
          {both && (
            <div className="segmented" role="group" aria-label={t('help.views')}>
              <button type="button" aria-pressed={tab === 'quick'} onClick={() => setTab('quick')}>{t('help.quickHelp')}</button>
              <button type="button" aria-pressed={tab === 'guide'} onClick={() => setTab('guide')}>{t('help.guide')}</button>
            </div>
          )}
          {tab === 'guide' && (
            <SearchField id="help-search" name="helpSearch" label={t('help.searchLabel')} placeholder={t('help.searchPlaceholder')}
              value={query} onChange={setQuery} />
          )}
          {/* The whole guide in a page of its own, at the top: the dialog's text can be long */}
          {guideLink && (
            <a className="btn help-open-guide" href={guideLink} target="_blank" rel="noopener" data-testid="help-open-guide">
              <Icon name="expand" /><span className="help-open-label">{t('guide.openInTab')}</span>
            </a>
          )}
        </Toolbar>
      )}
      {tab === 'quick' ? <QuickHelp content={quick} newTab /> : <GuideHelp chapter={pageKey} markdown={guide.content} english={guide.english} query={query} onSection={onSection} />}
    </>
  )
}

// The guide under the dialog's own h2: `##` is an h3, `###` an h4, `####` an h5; ids from guideHeadings()
function GuideHelp({ chapter, markdown, english, query, onSection }) {
  const { t } = useTranslation()
  const sections = useMemo(() => guideSections(markdown), [markdown])
  const ids = useMemo(() => guideHeadings(chapter, markdown, english).map((h) => h.id), [chapter, markdown, english])
  const idOf = (s) => (s.heading === null ? `help-section-${s.i}` : ids[s.heading])
  const q = query.trim().toLowerCase()
  const shown = sections
    .map((s, i) => ({ ...s, i }))
    .filter((s) => !q || s.title.toLowerCase().includes(q) || s.lines.some((l) => l.toLowerCase().includes(q)))
  const jump = (e, id) => {
    e.preventDefault()
    const head = document.getElementById(id)
    head?.scrollIntoView({ block: 'start' })
    head?.focus({ preventScroll: true })
    // A section without heading has no address in the guide
    if (!id.startsWith('help-section-')) onSection?.(id)
  }
  return (
    <>
      {shown.length > 2 && (
        <p className="small muted help-toc">
          {t('help.contentsLead')}
          {shown.map((s, k) => (
            <span key={s.i}>{k > 0 && ', '}<a className="text-link" href={`#${idOf(s)}`} onClick={(e) => jump(e, idOf(s))}>{s.title}</a></span>
          ))}
        </p>
      )}
      {shown.length === 0 ? <p className="muted">{t('help.noMatch')}</p> : (
        <div className="help-grid">
          {shown.map((s) => (
            <section key={s.i}>
              {s.title && <h3 id={idOf(s)} className="help-h2" tabIndex={-1}>{s.title}</h3>}
              {renderMarkdown(s.lines, { ids, first: (s.heading ?? -1) + 1, levelOffset: 1 })}
            </section>
          ))}
        </div>
      )}
    </>
  )
}

export default HelpDialog
