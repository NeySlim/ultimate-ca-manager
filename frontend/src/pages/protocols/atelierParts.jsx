/**
 * Small pieces the protocol pages draw with the mockup's classes: a field (the mockup's .field: label,
 * control, hint), a checkbox line, a list of URLs with copy and remove, and the views of a page as tabs.
 */
import { useEffect, useId, useLayoutEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon, IconBtn, Btn } from '../../components/atelier'
import { WithTip } from '../../components/atelier/HelpTip'
import { hintAsTip } from '../../components/atelier/hintRule'
import { useNotification } from '../../contexts'
import { useClipboard } from '../../hooks'

/**
 * The mockup's form field: label, control (children get `id` and `aria-describedby`), hint (a long
 * one in the « ? » beside the label), error.
 * `full` spans both columns of .form-fields, `short` takes the narrow width.
 */
export function Field({ label, hint, hintMode, error, full = false, short = false, children, id: given }) {
  const auto = useId()
  const id = given || `f${auto.replace(/:/g, '')}`
  const ids = [hint && `hint-${id}`, error && `err-${id}`].filter(Boolean).join(' ') || undefined
  const control = typeof children === 'function' ? children({ id, 'aria-describedby': ids, 'aria-invalid': error ? 'true' : undefined }) : children
  const tip = hintAsTip(hint, hintMode)
  return (
    <div className={['field', full ? 'full' : short ? 'short' : ''].filter(Boolean).join(' ')}>
      <WithTip tip={tip} id={`hint-${id}`} label={label} hint={hint}><label htmlFor={id}>{label}</label></WithTip>
      {control}
      {hint && !tip && <small id={`hint-${id}`}>{hint}</small>}
      {error && <p className="field-error" id={`err-${id}`}><Icon name="warning" /><span>{error}</span></p>}
    </div>
  )
}

/** A checkbox and its words on one line (the mockup's .checkbox-line). */
export function CheckLine({ checked, onChange, disabled, children, id }) {
  return (
    <label className="checkbox-line">
      <input type="checkbox" id={id} checked={!!checked} disabled={disabled || undefined} onChange={(e) => onChange?.(e.target.checked)} />
      {children}
    </label>
  )
}

/** A notice of the mockup: help (muted) or warn. */
export function Notice({ tone, icon, children, id, role }) {
  return (
    <p className={tone ? `notice ${tone}` : 'notice'} id={id} role={role}>
      <Icon name={icon || (tone === 'warn' || tone === 'bad' ? 'warning' : 'help')} /><span>{children}</span>
    </p>
  )
}

/**
 * URLs as record rows: the URL in mono, copy, and remove when allowed; then the field to add one.
 */
export function UrlList({ urls = [], label, onRemove, adding, onAdding, onAdd, busy, placeholder, empty }) {
  const { t } = useTranslation()
  const { copy } = useClipboard()
  const { showSuccess } = useNotification()
  return (
    <>
      {urls.length ? (
        <ul className="record-list">
          {urls.map((url, i) => (
            <li key={`${url}-${i}`}>
              <div className="rl-main"><span className="mono url">{url}</span></div>
              <div className="rl-action">
                <IconBtn quiet icon="copy" label={t('protocols.copyValue', { name: label })}
                  onClick={async () => { if (await copy(url)) showSuccess(t('common.copied')) }} />
                {onRemove && <IconBtn quiet icon="close" write label={t('protocols.removeUrl', { url })} disabled={busy || undefined} onClick={() => onRemove(i)} />}
              </div>
            </li>
          ))}
        </ul>
      ) : empty !== undefined && <p className="muted small">{empty}</p>}
      {onAdd && (adding !== null ? (
        <div className="url-add">
          <Field label={t('protocols.newUrl', { name: label })}>
            {(p) => (
              <input {...p} type="url" className="mono" placeholder={placeholder} value={adding} autoFocus
                onChange={(e) => onAdding(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') { e.preventDefault(); onAdd() }
                  if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onAdding(null) }
                }} />
            )}
          </Field>
          <div className="copy-url">
            <Btn icon="plus" write disabled={busy || !adding.trim() || undefined} onClick={onAdd}>{t('crlOcsp.addUrl')}</Btn>{' '}
            <Btn onClick={() => onAdding(null)}>{t('common.cancel')}</Btn>
          </div>
        </div>
      ) : (
        <div className="copy-url"><Btn icon="plus" write onClick={() => onAdding('')}>{t('crlOcsp.addUrl')}</Btn></div>
      ))}
    </>
  )
}

/**
 * The views of a page: a row of underlined tabs under its head, then the panel they control (`children`).
 * Every tab stays in the row; short of room the row scrolls, the shown tab brought into sight.
 * options: { value, label, count? }.
 */
export function ViewSwitch({ id, label, value, onChange, options, children }) {
  const { i18n } = useTranslation()
  const number = new Intl.NumberFormat(i18n?.language || undefined)
  const rowRef = useRef(null)
  const values = options.map((o) => o.value)
  const tabId = (v) => `${id}-tab-${v}`
  const panelId = `${id}-panel`

  useLayoutEffect(() => {
    const row = rowRef.current
    const tab = row?.querySelector('[aria-selected="true"]')
    if (tab) row.scrollLeft = tab.offsetLeft - (row.clientWidth - tab.offsetWidth) / 2
  }, [value, options.length])

  // The focus follows the view shown: the page may set the value later
  const focusNext = useRef(null)
  useEffect(() => {
    if (focusNext.current === null || focusNext.current !== value) return
    focusNext.current = null
    document.getElementById(tabId(value))?.focus({ preventScroll: true })
  })
  const onKey = (e) => {
    const n = values.length
    const i = values.indexOf(value)
    const to = { ArrowRight: (i + 1) % n, ArrowLeft: (i - 1 + n) % n, Home: 0, End: n - 1 }[e.key]
    if (to === undefined) return
    e.preventDefault()
    focusNext.current = values[to]
    onChange(values[to])
  }

  return (
    <>
      <div className="page-views">
        <div className="page-views-row" role="tablist" aria-label={label} ref={rowRef}>
          {options.map((o) => (
            <button key={o.value} type="button" role="tab" id={tabId(o.value)} data-view={o.value} className={o.value === value ? 'view-btn active' : 'view-btn'}
              aria-selected={o.value === value} aria-controls={panelId} tabIndex={o.value === value ? 0 : -1} onClick={() => onChange(o.value)} onKeyDown={onKey}>
              {o.label}
              {Number.isFinite(o.count) && <span className="counter">{number.format(o.count)}</span>}
            </button>
          ))}
        </div>
      </div>
      <div className="view-panel" role="tabpanel" id={panelId} aria-labelledby={tabId(value)}>{children}</div>
    </>
  )
}

/** Settings sections without a legend that only repeats their title: a lone group named as its card. */
export const soleLegendsOff = (sections) => sections.map((s) => (s.groups?.length === 1 && s.groups[0].legend === s.label
  ? { ...s, groups: [{ ...s.groups[0], legend: undefined }] } : s))
