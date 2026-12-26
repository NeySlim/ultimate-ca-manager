/**
 * The mockup's settingsView(), in pieces a page composes: the layout (table of contents beside the
 * main column), the jump select of a phone, one frame per section, its groups of fields, a test,
 * the sticky save bar and the history of changes. The layout's column is a `div.settings-form`
 * when the sections hold forms of their own (a form cannot nest one), a `<form>` otherwise.
 * SettingsView draws the whole form from data, as the mockup's settingsFields does.
 */
import { Component, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from './Icon'
import { CodeValue } from './Detail'
import { jumpTo, SECTION_JUMP } from './helpers'
import { DurationField } from './DurationField'
import { HelpTip, WithTip } from './HelpTip'
import { hintAsTip } from './hintRule'

/** A field's error under it: the warning icon and the words, named by aria-describedby. */
export function FieldError({ id, message }) {
  return <p className="field-error" id={id}><Icon name="warning" /><span>{message}</span></p>
}

// A section's own control that is not a field (a list of rows) names its key in extraKeys: [[key, label]]
const keysOf = (s) => [...s.groups.flatMap((g) => g.fields).filter((f) => !f.readonly).map((f) => f.key), ...(s.extraKeys || []).map(([k]) => k)]

/**
 * One field: a checkbox line, a read-only value, a select, or a text input, with its hint (a long
 * one in the « ? » beside the label, hintMode forcing either) and its error. field: { key, label, hint, hintMode, checkbox, readonly, options: [[value, label]], short, wide, numeric,
 * disabled, type (an input's type, e.g. password), placeholder, after (a node under a text input's hint),
 * describedBy (the id of that node while it is drawn), duration (a DurationField: value { amount, unit },
 * units, error) }
 */
export function SettingsField({ field: f, value, error, onChange }) {
  const id = `set-${f.key}`
  const ids = [f.hint && `hint-${id}`, f.describedBy, error && `err-${id}`].filter(Boolean).join(' ') || undefined
  const tip = hintAsTip(f.hint, f.hintMode)
  const hint = f.hint && !tip ? <small id={`hint-${id}`}>{f.hint}</small> : null
  const head = (labelEl) => <WithTip tip={tip} id={`hint-${id}`} label={f.label} hint={f.hint}>{labelEl}</WithTip>
  if (f.duration) {
    return <DurationField id={id} label={f.label} hint={f.hint} hintMode={f.hintMode} value={value} units={f.units} disabled={f.disabled}
      error={error || f.error || undefined} onChange={(v) => onChange(f.key, v)} />
  }
  if (f.checkbox) {
    const box = <input type="checkbox" id={id} data-setting={f.key} checked={!!value} disabled={f.disabled || undefined} aria-describedby={ids}
      onChange={(e) => onChange(f.key, e.target.checked)} />
    // The mockup's checkbox has no hint; one that has keeps it under the line, in the same cell
    if (f.hint) return <div className="field full">{head(<label className="checkbox-line">{box}{f.label}</label>)}{hint}</div>
    return <label className="checkbox-line field full">{box}{f.label}</label>
  }
  if (f.readonly) {
    // A value to read and copy (an endpoint URL): the copyable chip the docks use, not a greyed field
    return <div className="field full readonly-value" id={id} role="group" aria-labelledby={`label-${id}`} aria-describedby={ids}>{head(<span className="label" id={`label-${id}`}>{f.label}</span>)}<CodeValue value={f.readonly} kind="url" label={f.label} />{hint}</div>
  }
  if (f.options) {
    return (
      <div className={f.short ? 'field short' : 'field'}>
        {head(<label htmlFor={id}>{f.label}</label>)}
        <select id={id} data-setting={f.key} value={value ?? ''} disabled={f.disabled || undefined} aria-describedby={ids} aria-invalid={error ? 'true' : undefined} onChange={(e) => onChange(f.key, e.target.value)}>
          {optionTree(f.options)}
        </select>
        {hint}
      </div>
    )
  }
  return (
    <div className={['field', f.wide ? 'full' : f.short ? 'short' : ''].join(' ')}>
      {head(<label htmlFor={id}>{f.label}</label>)}
      <input id={id} data-setting={f.key} value={value ?? ''} inputMode={f.numeric ? 'numeric' : undefined} autoComplete={f.type === 'password' ? 'new-password' : 'off'} spellCheck={false}
        type={f.type || undefined} placeholder={f.placeholder} disabled={f.disabled || undefined} aria-describedby={ids} aria-invalid={error ? 'true' : undefined} onChange={(e) => onChange(f.key, e.target.value)} />
      {hint}
      {f.after}
      {error && <FieldError id={`err-${id}`} message={error} />}
    </div>
  )
}

/** Options [value, label] in order; a third element names an optgroup, consecutive options of one group share it. */
function optionTree(options) {
  const out = []
  for (const [o, l, g] of options) {
    const last = out[out.length - 1]
    if (g && last?.group === g) last.items.push([o, l])
    else out.push(g ? { group: g, items: [[o, l]] } : { option: [o, l] })
  }
  return out.map((x) => (x.group
    ? <optgroup key={`g-${x.group}`} label={x.group}>{x.items.map(([o, l]) => <option key={o} value={o}>{l}</option>)}</optgroup>
    : <option key={x.option[0]} value={x.option[0]}>{x.option[1]}</option>))
}

/** One section that fails to render leaves the others on the page. */
class SectionBoundary extends Component {
  constructor(props) { super(props); this.state = { failed: false } }
  static getDerivedStateFromError() { return { failed: true } }
  render() { return this.state.failed ? this.props.fallback : this.props.children }
}

/**
 * The frame of a section (settingsSection()): its heading, the refusal of its last save, then its
 * body. `aside` sits at the right of the heading (a state of the section).
 */
export function SettingsFrame({ id, label, desc, error, aside, children }) {
  const { t } = useTranslation()
  // A long description waits in the « ? » beside the title
  const tip = hintAsTip(desc)
  const title = <h2 id={`set-title-${id}`} tabIndex={-1}>{label}</h2>
  return (
    <section className="panel settings-section" id={`set-sec-${id}`} aria-labelledby={`set-title-${id}`} aria-describedby={tip ? `set-desc-${id}` : undefined}>
      <header className="panel-heading">
        <div>
          {tip ? <span className="field-head">{title}<HelpTip id={`set-desc-${id}`} label={label}>{desc}</HelpTip></span> : title}
          {desc && !tip && <p>{desc}</p>}
          {error && <p className="field-error" role="alert"><Icon name="warning" /><span>{error}</span></p>}
        </div>
        {aside}
      </header>
      <div className="settings-body">
        <SectionBoundary fallback={<p className="field-error" role="alert"><Icon name="warning" /><span>{t('sectioned.sectionFailed')}</span></p>}>
          {children}
        </SectionBoundary>
      </div>
    </section>
  )
}

/**
 * A group of fields: `fieldset.settings-group`, its legend, the two (four) column grid; `grid={false}`
 * for blocks stacked one under the other. `hint` says what the group does, under its legend (absent from the mockup).
 */
/**
 * `legendHidden`: a legend that would repeat its card's title is kept for assistive technology only.
 * `wide`: the group keeps the whole card even beside another group, where the groups go two abreast
 * (adjust.css): a table, a result, long URLs. A group alone in its run takes the card without it; a short
 * list (the Account's security records) stays on half a card.
 */
export function SettingsGroup({ legend, hint, hintMode, grid = true, legendHidden = false, wide = false, children, ...rest }) {
  // A long hint waits in the « ? » beside the legend; under a legend kept for assistive technology, it stays in view
  const tip = !legendHidden && hintAsTip(hint, hintMode)
  const lid = useId()
  if (tip) {
    return (
      <fieldset className={wide ? 'settings-group wide' : 'settings-group'} aria-labelledby={`legend-${lid}`} aria-describedby={`hint-${lid}`} {...rest}>
        <legend><span id={`legend-${lid}`}>{legend}</span><HelpTip id={`hint-${lid}`} label={legend}>{hint}</HelpTip></legend>
        <div className={grid ? 'settings-grid' : 'settings-stack'}>{children}</div>
      </fieldset>
    )
  }
  return (
    <fieldset className={wide ? 'settings-group wide' : 'settings-group'} {...rest}>
      <legend className={legendHidden ? 'sr-only' : undefined}>{legend}</legend>
      {hint && <p className="group-hint">{hint}</p>}
      <div className={grid ? 'settings-grid' : 'settings-stack'}>{children}</div>
    </fieldset>
  )
}

/**
 * A section's test (`.settings-test`): the button, then its result in the tone of the outcome, or
 * the hint at rest. result: { ok, text } | null. A field the test needs (`children`) precedes it.
 * `write={false}` for a check that only reads (the write guard lets it run); `primary` when it is the page's one action.
 */
export function SettingsTest({ id, label, icon = 'send', onTest, busy = false, result, hint, hintMode, buttonRef, write = true, primary = false, children }) {
  // At rest a long hint waits in the « ? » beside the button; the result, once there, takes the line
  const tip = hintAsTip(hint, hintMode)
  return (
    <div className="settings-test">
      {children}
      <button type="button" className={primary ? 'btn primary' : 'btn'} id={`test-${id}`} data-settings-test={id} data-write={write ? '' : undefined} ref={buttonRef} disabled={busy || undefined} onClick={onTest}
        aria-describedby={tip ? `test-hint-${id}` : undefined}>
        <Icon name={icon} />{label}
      </button>
      {tip && <HelpTip id={`test-hint-${id}`} label={label}>{hint}</HelpTip>}
      {result ? (
        <p className={`test-result ${result.ok ? 'good' : 'bad'}`} id={`test-result-${id}`} role="status"><Icon name={result.ok ? 'check' : 'warning'} /><span>{result.text}</span></p>
      ) : tip ? null : (
        <p className="test-result muted" id={`test-result-${id}`}><Icon name="help" /><span>{hint}</span></p>
      )}
    </div>
  )
}

/**
 * A section from data: its groups of fields and its test.
 * test: { label, onTest, result: { ok, text } | null, hint, busy }
 */
export function SettingsSection({ section: s, values, errors, onChange }) {
  return (
    <SettingsFrame id={s.id} label={s.label} desc={s.desc} error={s.error}>
      {s.groups.map((g, gi) => (
        <SettingsGroup key={g.legend ?? gi} legend={g.legend}>
          {g.fields.map((f) => (
            <SettingsField key={f.key} field={f} value={values[f.key]} error={errors[f.key]} onChange={onChange} />
          ))}
        </SettingsGroup>
      ))}
      {s.children}
      {s.test && <SettingsTest id={s.id} label={s.test.label} onTest={s.test.onTest} busy={s.test.busy} result={s.test.result} hint={s.test.hint} hintMode={s.test.hintMode} />}
    </SettingsFrame>
  )
}

const TOC_MARGIN = 8
const attrValue = (id) => String(id).replace(/["\\]/g, '\\$&')
const reducedMotion = () => !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

const plainClick = (e) => e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey

// A section has begun once its top (less its scroll margin) is within a line of the top of the scroll area, as in the guide
const READ_LINE = 34
const BY_HAND = ['wheel', 'touchstart', 'keydown', 'pointerdown']
// A jump ends at its scrollend, or once its scroll has paused this long (no scrollend, or a jump that moved nothing)
const SETTLE_MS = 150
const SETTLE_SCROLLEND_MS = 1000

/** What scrolls the page: its scroll area when that scrolls, the document otherwise. */
function scrollerOf(from) {
  const view = from?.closest('.scroll-view')
  const own = !!view && view.scrollHeight > view.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(view).overflowY)
  return { view, own, box: own ? view : document.scrollingElement || document.documentElement }
}

const atFoot = (box) => box.scrollTop > 0 && box.scrollTop + box.clientHeight >= box.scrollHeight - 2

/** The section being read: the last one begun, or the last of all once the page is scrolled to its foot. */
function sectionAt(ids, from) {
  const { view, own, box } = scrollerOf(from)
  if (atFoot(box)) return ids[ids.length - 1]
  const top = (own ? view.getBoundingClientRect().top : 0) + (parseFloat(getComputedStyle(box).scrollPaddingTop) || 0)
  let at = ids[0]
  for (const id of ids) {
    const node = document.getElementById(`set-sec-${id}`)
    if (!node) continue
    if (node.getBoundingClientRect().top - (parseFloat(getComputedStyle(node).scrollMarginTop) || 0) > top + READ_LINE) break
    at = id
  }
  return at
}

/**
 * With `follow`, the section to mark: the section being read, measured once a frame on a scroll, a resize or a change of
 * the page's height, and only while `ref` is shown. A jump (holdSection) is held through its own scroll, and stays marked
 * after it until the next scroll. The address is not touched.
 */
function useSectionInView(ref, sections, current, follow) {
  const [shown, setShown] = useState(current)
  const jump = useRef({ held: false, pinned: false, timer: 0 })
  const last = useRef(current)
  useEffect(() => {
    if (last.current === current) return
    last.current = current
    jump.current.pinned = true
    setShown(current)
  }, [current])
  const ids = sections.map((s) => s.id).join('\n')
  useEffect(() => {
    if (!follow) return undefined
    const list = ids.split('\n')
    const j = jump.current
    const settle = 'onscrollend' in window ? SETTLE_SCROLLEND_MS : SETTLE_MS
    let frame = 0
    const release = () => { clearTimeout(j.timer); j.held = false }
    // A jump over: a scroll the hold swallowed (scroll bar, reader) has moved the page off it, so the mark follows again
    const settled = () => {
      release()
      if (!j.pinned || !ref.current?.offsetParent || atFoot(scrollerOf(ref.current).box)) return
      if (sectionAt(list, ref.current) !== j.id) { j.pinned = false; later() }
    }
    const arm = () => { clearTimeout(j.timer); j.timer = setTimeout(settled, settle) }
    const mark = () => {
      frame = 0
      if (j.held || j.pinned || !ref.current?.offsetParent) return
      setShown(sectionAt(list, ref.current))
    }
    const later = () => { if (!frame) frame = requestAnimationFrame(mark) }
    const ours = (e) => e.target === document || e.target === ref.current?.closest('.scroll-view')
    const onJump = (e) => { j.held = true; j.pinned = true; j.id = e.detail; setShown(e.detail); arm() }
    const onScroll = (e) => {
      if (!ours(e)) return
      if (j.held) { arm(); return }
      j.pinned = false
      later()
    }
    const onEnd = (e) => { if (ours(e) && j.held) settled() }
    const onResize = () => { if (!j.held) later() }
    const area = ref.current?.closest('.settings-layout')
    const observer = typeof ResizeObserver === 'undefined' || !area ? null : new ResizeObserver(onResize)
    observer?.observe(area)
    window.addEventListener(SECTION_JUMP, onJump)
    window.addEventListener('resize', onResize)
    BY_HAND.forEach((n) => window.addEventListener(n, release, { capture: true, passive: true }))
    document.addEventListener('scroll', onScroll, { capture: true, passive: true })
    document.addEventListener('scrollend', onEnd, { capture: true, passive: true })
    return () => {
      observer?.disconnect()
      if (frame) cancelAnimationFrame(frame)
      clearTimeout(j.timer)
      window.removeEventListener(SECTION_JUMP, onJump)
      window.removeEventListener('resize', onResize)
      BY_HAND.forEach((n) => window.removeEventListener(n, release, { capture: true }))
      document.removeEventListener('scroll', onScroll, { capture: true })
      document.removeEventListener('scrollend', onEnd, { capture: true })
    }
  }, [follow, ids, ref])
  return follow ? shown : current
}

// Consecutive sections of one `group` (its title) together; those of no group in a run without a title
const runsOf = (sections) => sections.reduce((runs, s) => {
  const last = runs.at(-1)
  if (last && last.title === s.group) last.items.push(s)
  else runs.push({ title: s.group, items: [s] })
  return runs
}, [])

/**
 * The table of contents: a link per section, under its group's title when the sections name one (`group`), marked « À corriger » or « Modifié »; `current` is the
 * shown one, or with `follow` the one being read as the page scrolls. `hrefFor` gives a link that opens
 * the section in a new tab (the mockup's anchor otherwise).
 */
export function SettingsToc({ sections, flags = {}, current, label, onJump, hrefFor, follow = false }) {
  const { t } = useTranslation()
  const ref = useRef(null)
  const marked = useSectionInView(ref, sections, current, follow)
  // Sticky at the top of the scroll area, never taller than what it shows: its last entries stay reachable
  useEffect(() => {
    const toc = ref.current
    const view = toc?.closest('.scroll-view')
    if (!view) return undefined
    const fit = () => {
      const pad = parseFloat(getComputedStyle(view).paddingBottom) || 0
      toc.style.maxHeight = view.clientHeight ? `${view.clientHeight - pad}px` : ''
    }
    fit()
    window.addEventListener('resize', fit)
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(fit)
    observer?.observe(view)
    return () => { window.removeEventListener('resize', fit); observer?.disconnect() }
  }, [])
  // The entry shown stays in view inside the table of contents (its own scroll only, never the page's)
  const first = useRef(true)
  useEffect(() => {
    const toc = ref.current
    const link = marked && toc?.querySelector(`[data-jump="${attrValue(marked)}"]`)
    const instant = first.current
    first.current = false
    if (!link || !toc.clientHeight) return
    // The first entry of a group comes with the group's title
    const start = link.closest('li')?.previousElementSibling ? link : link.closest('.toc-group') || link
    const top = start.offsetTop
    const bottom = link.offsetTop + link.offsetHeight
    const to = top < toc.scrollTop + TOC_MARGIN ? top - TOC_MARGIN
      : bottom > toc.scrollTop + toc.clientHeight - TOC_MARGIN ? bottom - toc.clientHeight + TOC_MARGIN : null
    if (to !== null) toc.scrollTo?.({ top: Math.max(0, to), behavior: instant || reducedMotion() ? 'auto' : 'smooth' })
  }, [marked, sections.length])
  const list = (items, labelledBy) => (
    <ul aria-labelledby={labelledBy}>
      {items.map((s) => (
        <li key={s.id}>
          <a href={hrefFor ? hrefFor(s.id) : `#set-sec-${s.id}`} data-jump={s.id} aria-current={marked === s.id ? 'true' : undefined}
            onClick={(e) => {
              if (!plainClick(e)) return
              e.preventDefault()
              jumpTo(s.id)
              onJump?.(s.id)
            }}>
            <Icon name={s.icon} /><span>{s.label}</span>
            {flags[s.id] === 'error' ? <span className="toc-flag bad"><Icon name="warning" />{t('sectioned.flagError')}</span>
              : flags[s.id] === 'modified' ? <span className="toc-flag">{t('sectioned.flagModified')}</span> : null}
          </a>
        </li>
      ))}
    </ul>
  )
  const runs = runsOf(sections)
  return (
    <nav className="settings-toc" id="settings-toc" aria-label={label} ref={ref}>
      {runs.some((r) => r.title) ? runs.map((r, i) => (
        <div key={r.items[0].id} className={r.title ? 'toc-group' : 'toc-group untitled'}>
          {r.title && <h2 className="toc-group-head" id={`toc-group-${i}`}>{r.title}</h2>}
          {list(r.items, r.title ? `toc-group-${i}` : undefined)}
        </div>
      )) : list(sections)}
    </nav>
  )
}

/** The table of contents of a phone: `.field.settings-jump`, a select that jumps to the section (`follow`: as SettingsToc). */
export function SettingsJump({ sections, current, onJump, follow = false }) {
  const { t } = useTranslation()
  const ref = useRef(null)
  const marked = useSectionInView(ref, sections, current, follow)
  const option = (s) => <option key={s.id} value={s.id}>{s.label}</option>
  return (
    <div className="field settings-jump" ref={ref}>
      <label htmlFor="settings-jump">{t('sectioned.jumpLabel')}</label>
      <select id="settings-jump" value={marked || sections[0]?.id || ''} onChange={(e) => { jumpTo(e.target.value); onJump?.(e.target.value) }}>
        {runsOf(sections).map((r) => (r.title
          ? <optgroup key={r.items[0].id} label={r.title}>{r.items.map(option)}</optgroup> : r.items.map(option)))}
      </select>
    </div>
  )
}

/**
 * The save bar (settingsState() and its buttons), then the polite announcement. Pending fields
 * are named by `pending` (labels), else counted (`count`, `sections`); `failed` names the sections
 * whose save the server refused. `submit` makes Enregistrer the submit of an enclosing form.
 * `head`: drawn in the page head, its state cut to two lines and given whole as the title.
 */
export function SettingsSaveBar({ dirty, pending = [], count = 0, sections = [], failed = [], lastSaved, saving = false, disabled = false,
  onReset, onSave, submit = false, stateRef, announce = '', head = false }) {
  const { t } = useTranslation()
  const saved = lastSaved && (lastSaved.by
    ? t('sectioned.lastSavedBy', { date: lastSaved.at, user: lastSaved.by }) : t('sectioned.lastSaved', { date: lastSaved.at }))
  const [icon, lead, rest] = failed.length ? ['warning', t('sectioned.saveFailedTitle'), t('sectioned.saveFailedIn', { sections: failed.join(', ') })]
    : dirty ? ['warning', t('sectioned.pendingTitle'), pending.length
      ? t('sectioned.pendingFields', { fields: pending.join(', ') })
      : t('sectioned.pendingCount', { count, sections: sections.join(', ') })]
      : ['check', '', saved ? `${t('sectioned.nothingPending')} ${saved}` : t('sectioned.nothingPending')]
  const bar = ['settings-savebar', dirty && 'dirty', head && 'in-head'].filter(Boolean).join(' ')
  // In the head the two buttons wrap as one, under the state when it lacks room beside them
  const buttons = (
    <>
      <button type="button" className="btn" id="settings-reset" data-action="settings-reset" disabled={!dirty || saving} onClick={onReset}>{t('sectioned.undo')}</button>
      <button type={submit ? 'submit' : 'button'} className="btn primary" id="settings-save" data-write="" disabled={!dirty || saving || disabled}
        onClick={submit ? undefined : onSave}>
        <Icon name="check" />{saving ? t('sectioned.saving') : t('common.save')}
      </button>
    </>
  )
  return (
    <>
      <div className={bar} id="settings-savebar">
        <p className="settings-state" id="settings-state" tabIndex={-1} ref={stateRef} title={head ? `${lead}${rest}` : undefined}>
          <Icon name={icon} /><span className="settings-state-text">{lead && <strong>{lead}</strong>}{rest}</span>
        </p>
        {head ? <span className="settings-save-buttons">{buttons}</span> : buttons}
      </div>
      <p className="sr-only" id="settings-announce" role="status" aria-live="polite">{announce}</p>
    </>
  )
}

/** The history of changes under the form: `section.panel.settings-history`, its records in `.panel-content`. */
export function SettingsHistory({ title, text, children }) {
  return (
    <section className="panel settings-history" aria-labelledby="set-history-title">
      <header className="panel-heading"><div><h2 id="set-history-title">{title}</h2>{text && <p>{text}</p>}</div></header>
      <div className="panel-content">{children}</div>
    </section>
  )
}

/**
 * The layout: `.scroll-view > .settings-layout`, the table of contents, then the main column with
 * the form (its jump select, sections and save bar as `children`) and the history under it.
 * onSubmit: a `<form>` (its fields only); without it a `div.settings-form` that hears its keys.
 */
export function SettingsLayout({ toc, history, onSubmit, onKeyDown, children }) {
  return (
    <div className="scroll-view" id="view-scroll">
      <div className="settings-layout">
        {toc}
        <div className="settings-main">
          {onSubmit ? (
            <form className="settings-form" id="settings-form" noValidate onSubmit={(e) => { e.preventDefault(); onSubmit() }}>{children}</form>
          ) : (
            <div className="settings-form" id="settings-form" onKeyDown={onKeyDown}>{children}</div>
          )}
          {history}
        </div>
      </div>
    </div>
  )
}

/**
 * The whole form from data (the mockup's settingsFields).
 * @param {object} p
 * @param {Array} p.sections  { id, label, icon, desc, groups: [{ legend, fields }], test?, error?, children?, extraKeys? }
 * @param {object} p.values  the draft, field by field
 * @param {object} p.errors  field key -> message
 * @param {string[]} p.changed  keys of the fields changed against the saved values
 * @param {(key, value) => void} p.onChange
 * @param {() => void} p.onSave  the form's submit (Enregistrer)
 * @param {() => void} p.onReset  Annuler les modifications
 * @param {{ at, by }} [p.lastSaved]
 * @param {string[]} [p.failed]  sections whose save failed
 * @param {string} [p.announce]  the polite announcement after a save or a refusal
 * @param {{ title, text, children }} [p.history]
 * @param {import('react').Ref} [p.stateRef]  takes the focus after a save or a reset
 * @param {string} [p.current]  the section shown (a link that names one); `onJump` hears each jump, to keep it in the address
 */
export function SettingsView({ sections, values, errors = {}, changed = [], onChange, onSave, onReset, lastSaved, saving = false, failed = [], announce = '', history, stateRef, current, tocLabel, onJump }) {
  const labelOf = Object.fromEntries([...sections.flatMap((s) => s.groups.flatMap((g) => g.fields)).map((f) => [f.key, f.label]), ...sections.flatMap((s) => s.extraKeys || [])])
  const flags = Object.fromEntries(sections.map((s) => {
    const keys = keysOf(s)
    return [s.id, keys.some((k) => errors[k]) || s.error ? 'error' : keys.some((k) => changed.includes(k)) ? 'modified' : '']
  }))
  return (
    <SettingsLayout
      toc={<SettingsToc sections={sections} flags={flags} current={current} label={tocLabel} onJump={onJump} />}
      history={history && <SettingsHistory title={history.title} text={history.text}>{history.children}</SettingsHistory>}
      onSubmit={() => onSave?.()}
    >
      <SettingsJump sections={sections} current={current} onJump={onJump} />
      {sections.map((s) => <SettingsSection key={s.id} section={s} values={values} errors={errors} onChange={onChange} />)}
      <SettingsSaveBar dirty={changed.length > 0} pending={changed.map((k) => labelOf[k] || k)} failed={failed} lastSaved={lastSaved}
        saving={saving} onReset={onReset} submit stateRef={stateRef} announce={announce} />
    </SettingsLayout>
  )
}

export default SettingsView
