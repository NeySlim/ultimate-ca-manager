/** Finds a setting by its name, its section's or its key: a list under the field, whose choice opens the field itself. */
import { useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { Icon } from '../../components/atelier'
import { ALL_FIELDS } from './fieldLabels'
import { MOVED_SECTIONS, placeOf, sectionHref } from './sections'

const SHOWN = 8
// Accents and case make no difference: « périmètre » is found by « perim »
const plain = (s) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

export default function SettingsSearch({ sections }) {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const listId = useId()
  const input = useRef(null)
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [at, setAt] = useState(0)

  const index = useMemo(() => {
    const entry = (label, place, href, words = '') => ({ label, place, href, name: plain(label), text: plain(`${label} ${place} ${words}`) })
    const all = [
      ...sections.map((s) => entry(t(s.labelKey), t('common.settings'), sectionHref(s.id))),
      ...MOVED_SECTIONS.map((s) => entry(t(s.labelKey), '', s.href)),
      ...ALL_FIELDS.flatMap((field) => {
        const place = placeOf(field, sections)
        return place ? [entry(t(field.labelKey), t(place.labelKey), `${place.href}#${field.id}`, field.key.replace(/[._]/g, ' '))] : []
      }),
    ]
    // Two settings behind one field (the syslog transport and its TLS) are found once
    return all.filter((e, i) => all.findIndex((o) => o.label === e.label && o.place === e.place) === i)
  }, [t, i18n?.language, sections]) // eslint-disable-line react-hooks/exhaustive-deps

  const words = plain(query).split(/\s+/).filter(Boolean)
  const found = words.length
    ? index.filter((e) => words.every((w) => e.text.includes(w)))
      .map((e, i) => ({ e, i, rank: words.every((w) => e.name.includes(w)) ? 0 : 1 })).sort((a, b) => a.rank - b.rank || a.i - b.i)
      .slice(0, SHOWN).map(({ e }) => e)
    : []
  const shown = open && words.length > 0
  const go = (entry) => {
    setOpen(false)
    setQuery('')
    navigate(entry.href)
  }
  const onKeyDown = (e) => {
    if (e.key === 'Escape' && query) { e.preventDefault(); setQuery(''); setOpen(false); return }
    if (!shown || !found.length) return
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      setAt((n) => (n + (e.key === 'ArrowDown' ? 1 : found.length - 1)) % found.length)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      go(found[Math.min(at, found.length - 1)])
    }
  }

  return (
    <div className="settings-search" role="search" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false) }}>
      <label className="search">
        <Icon name="search" />
        <input ref={input} id="settings-search" type="search" role="combobox" autoComplete="off" aria-label={t('settings.search.label')} placeholder={t('settings.search.label')}
          aria-expanded={shown} aria-controls={listId} aria-autocomplete="list" aria-activedescendant={shown && found.length ? `${listId}-${Math.min(at, found.length - 1)}` : undefined}
          value={query} onFocus={() => setOpen(true)} onKeyDown={onKeyDown} onChange={(e) => { setQuery(e.target.value); setOpen(true); setAt(0) }} />
      </label>
      <ul className="pop-menu settings-found" id={listId} role="listbox" aria-label={t('settings.search.results')} hidden={!shown}>
        {found.map((entry, i) => (
          <li key={`${entry.href}|${entry.label}`} id={`${listId}-${i}`} role="option" aria-selected={i === at}
            onMouseDown={(e) => e.preventDefault()} onMouseEnter={() => setAt(i)} onClick={() => go(entry)}>
            <span>{entry.label}</span>{entry.place && <small>{entry.place}</small>}
          </li>
        ))}
        {shown && !found.length && <li className="none" role="option" aria-selected="false" aria-disabled="true">{t('settings.search.none')}</li>}
      </ul>
    </div>
  )
}
