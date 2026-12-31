/**
 * A renewal on one screen: what changes, now and once renewed, and the one entry it has, its duration.
 * What the certificate keeps (the server signs the same subject, names and extensions) stays folded.
 */
import { useEffect, useId, useRef, useState } from 'react'
import { Icon } from '../../../components/atelier/Icon'
import { Facts } from '../../../components/atelier/Detail'
import { DurationInputs } from '../../../components/atelier/DurationField'
import { CabfRefusal } from '../../../components/cabf/CabfRefusal'
import { HOURS_BELOW_SECONDS, durationBody, durationErrorText, durationFromStored, durationSeconds, durationWords } from '../../../lib/duration'
import { certificateKeyLabel, extKeyUsageName } from '../../../lib/certificateDetail'
import { originalDurationSeconds } from '../../../lib/renewalPrompt'
import { isNoExpiry } from '../../../lib/expiry'
import { serverMs } from '../../../lib/serverTime'
import { cabfRefusalOf } from '../../../lib/cabf'
import { dnLabel } from '../../../lib/dnLabel'
import { formatDate } from '../../../lib/utils'
import { EKU_DEFAULTS_BY_TYPE, EKU_NAME, MUST_STAPLE_OID, P, SUBJECT_FIELDS } from './issueForm'
import { SAN_FIELDS, caLine, certificateHash, certificateType, listOf } from './describeRequest'
import { FieldError } from './fields'
import { certificatesService } from '../../../services'
import { MAX_OLD_DAYS, oldChoiceBody, oldDaysValid, renewalChoiceOf } from '../../../lib/previousVersions'
import { OldCertificateChoice } from '../previous/OldCertificateChoice'

const R = 'certificates.renewForm.'

/** What the certificate keeps, a row per fact it has. */
function Kept({ certificate, issuer, cas, t }) {
  const usages = certificate?.extensions?.extended_key_usage?.usages
  const ekus = Array.isArray(usages) ? usages : (EKU_DEFAULTS_BY_TYPE[certificateType(certificate)] || []).map((oid) => ({ oid }))
  const ekuName = ({ oid, name }) => (EKU_NAME[oid] ? t(`${P}eku.${EKU_NAME[oid]}`) : name && name !== oid ? extKeyUsageName(name) : oid)
  const line = issuer ? caLine(issuer, cas, t) : null
  const names = SAN_FIELDS.flatMap(([field, type]) => listOf(certificate?.[field]).map((v) => `${type} : ${v}`))
  const others = (certificate?.extensions?.other_extensions || []).filter((x) => x?.oid && x.oid !== MUST_STAPLE_OID)
  // A certificate issued without a description takes its name
  const described = certificate?.descr || certificate?.description
  const lines = (list) => list.map((text) => <div key={text}>{text}</div>)
  const row = (key, label, value, more) => value && { key, label, value, 'data-row': key, ...more }
  return (
    <Facts items={[
      row('ca', t(`${P}authority`), line ? <>{line.text}<span className="muted">{line.muted}</span></> : certificate?.issuer_name),
      row('template', t(`${P}template`), certificate?.template_name),
      row('sans', t(`${P}sansLegend`), names.length > 0 && lines(names)),
      ...SUBJECT_FIELDS.map(([key, attr]) => row(`subject-${key}`, attr ? dnLabel(t, attr) : t('common.email'), certificate?.[key])),
      row('ekus', t(`${P}ekus`), ekus.length > 0 && lines(ekus.map(ekuName))),
      row('hash', t(`${P}hash`), certificateHash(certificate)),
      row('ocsp', t('certificates.ocspMustStaple'), certificate?.ocsp_must_staple && t(`${P}yes`)),
      row('extensions', t('customExtensions.title'), others.length > 0
        && lines(others.map((x) => `${x.oid} = ${x.value_hex || ''}${x.critical ? ` · ${t(`${P}critical`)}` : ''}`)), { long: true }),
      row('description', t(`${P}description`), described !== (certificate?.cn || certificate?.common_name) && described, { long: true }),
    ]} />
  )
}

/**
 * onSubmit(body, { kind: 'renew' }) resolves to what onSent gets, or throws the server's refusal, shown
 * here; body names no duration while it is left as it was, which the server then keeps to the second, and
 * always the fate of the old certificate as the form showed it. onRevoke: the way out for an exposed key.
 */
export function RenewForm({ certificate, cas = [], onSubmit, onSent, onCancel, onRevoke, t }) {
  const uid = useId().replace(/:/g, '')
  const id = (name) => `${uid}-${name}`
  const [now] = useState(() => Date.now())
  const original = originalDurationSeconds(certificate)
  const [duration, setDuration] = useState(() => (original ? durationFromStored(null, original) : { amount: '', unit: 'days' }))
  const [invalid, setInvalid] = useState('')
  const [refused, setRefused] = useState(null)
  const refusal = useRef(null)
  const [sending, setSending] = useState(false)
  // A ref, not state: a fast second click lands before React renders again
  const sent = useRef(false)
  const [open, setOpen] = useState(false)
  // A list row names no default: the detail does. Unknown, nothing is said nor sent
  const [detail, setDetail] = useState(certificate)
  const [old, setOld] = useState(() => (certificate?.old_certificate_default ? renewalChoiceOf(certificate.old_certificate_default) : null))
  const [oldInvalid, setOldInvalid] = useState('')
  const asked = !certificate?.old_certificate_default && certificate?.id
  useEffect(() => {
    if (!asked) return undefined
    let live = true
    Promise.resolve().then(() => certificatesService.getById(asked)).then((res) => {
      const read = res?.data
      if (!live || !read?.old_certificate_default) return
      setDetail(read)
      setOld(renewalChoiceOf(read.old_certificate_default))
    }).catch(() => {})
    return () => { live = false }
  }, [asked])
  // Brought above the buttons that stay at the foot, again when the choice of the old certificate comes late
  const choosesOld = !!old
  useEffect(() => { if (refused) refusal.current?.scrollIntoView?.({ block: 'center' }) }, [refused, choosesOld])

  const issuer = cas.find((c) => certificate?.caref && c.refid === certificate.caref) || null
  const typed = String(duration.amount ?? '').trim() !== ''
  const seconds = typed ? durationSeconds(duration) : original
  const kept = !typed || (original && seconds === original)
  const day = (at, length = Infinity) => formatDate(new Date(at).toISOString(), { time: length < HOURS_BELOW_SECONDS })

  // The server ends the certificate with its authority at the latest
  const caEnd = issuer?.valid_to && !isNoExpiry(issuer.valid_to) ? serverMs(issuer.valid_to) : Infinity
  const wanted = seconds ? now + seconds * 1000 : NaN
  const end = Math.min(wanted, caEnd)
  const endless = !typed && isNoExpiry(certificate?.valid_to)
  const known = Number.isFinite(end) && !durationErrorText(duration, t)
  const before = serverMs(certificate?.valid_to)
  const after = endless ? t('common.noExpiry') : known ? day(end, seconds) : '–'

  const submit = async (event) => {
    event.preventDefault()
    if (sent.current) return
    const problem = kept ? '' : durationErrorText(duration, t)
    setInvalid(problem)
    if (problem) { document.getElementById(id('days'))?.focus(); return }
    const badDays = old?.policy === 'after_days' && !oldDaysValid(old.days)
    setOldInvalid(badDays ? t('previousVersions.choice.daysInvalid', { max: MAX_OLD_DAYS }) : '')
    if (badDays) { document.getElementById(`${id('old')}_days`)?.focus(); return }
    sent.current = true
    setSending(true)
    setRefused(null)
    try {
      onSent?.(await onSubmit({ ...(kept ? {} : durationBody(duration)), ...(old && oldChoiceBody(old)) }, { kind: 'renew' }))
    } catch (err) {
      setRefused({ cabf: cabfRefusalOf(err), message: err?.message || t('common.operationFailed') })
    } finally {
      sent.current = false
      setSending(false)
    }
  }

  const key = certificateKeyLabel(certificate, t) || ''
  return (
    <form className="renew-form" onSubmit={submit} noValidate data-testid="renew-form">
      <table className="renew-compare">
        <thead><tr><td /><th scope="col">{t(`${R}now`)}</th><th scope="col">{t(`${R}after`)}</th></tr></thead>
        <tbody>
          <tr data-row="expiry">
            <th scope="row">{t(`${R}expires`)}</th>
            <td>{certificate?.valid_to ? (isNoExpiry(certificate.valid_to) ? t('common.noExpiry') : day(before, original ?? undefined)) : '–'}</td>
            <td><strong>{after}</strong></td>
          </tr>
          <tr data-row="key"><th scope="row">{t(`${R}key`)}</th><td>{key || '–'}</td><td>{t(`${R}newKey`, { key })}</td></tr>
        </tbody>
      </table>
      {!!issuer?.cabf_mode && (
        <p className="notice warn" data-testid="issue-cabf-renew"><Icon name="warning" /><span>{t(`${P}renewCabfNotice`)}</span></p>
      )}
      <div className="field duration-field">
        <label htmlFor={id('days')}>{t(`${P}validity`)}</label>
        <DurationInputs id={id('days')} value={duration} t={t} onChange={(v) => { setInvalid(''); setDuration(v) }}
          inputProps={{ 'data-autofocus': '', 'aria-invalid': invalid ? 'true' : undefined,
            'aria-describedby': [original && !kept && id('was'), invalid && id('err')].filter(Boolean).join(' ') || undefined }} />
        {original && !kept ? <small id={id('was')}>{t(`${R}was`, { duration: durationWords(original, t) })}</small> : null}
        <FieldError id={id('err')} message={invalid} />
      </div>
      {known && !endless && (end < wanted ? (
        <p className="notice warn" data-testid="renew-capped"><Icon name="warning" /><span>{t(`${R}capped`, { ca: issuer.descr || issuer.common_name, date: day(caEnd) })}</span></p>
      ) : (end <= before || after === day(before, seconds)) && (
        <p className="notice warn" data-testid="renew-no-gain"><Icon name="warning" /><span>{t(`${R}noGain`)}</span></p>
      ))}
      {old && <OldCertificateChoice id={id('old')} value={old} certificate={detail} heldBy={detail?.old_certificate_default?.held_by} error={oldInvalid} t={t}
        onChange={(v) => { setOldInvalid(''); setOld(v) }} />}
      {onRevoke && (
        <p className="small muted">{t('previousVersions.compromised')}{' '}
          <button type="button" className="text-link" data-action="revoke-instead" disabled={sending} onClick={onRevoke}>{t('previousVersions.compromisedRevoke')}</button></p>
      )}
      <div className={open ? 'advanced open' : 'advanced'}>
        <button type="button" className="advanced-toggle" aria-expanded={open} aria-controls={id('kept')} onClick={() => setOpen(!open)}>
          <Icon name={open ? 'down' : 'right'} /><span>{t(`${R}kept`)}</span><small>{t(`${R}keptHint`)}</small>
        </button>
        <div id={id('kept')} hidden={!open}><Kept certificate={certificate} issuer={issuer} cas={cas} t={t} /></div>
      </div>
      {refused?.cabf && <div ref={refusal}><CabfRefusal refusal={refused.cabf} t={t} /></div>}
      {refused && !refused.cabf && (
        <div ref={refusal} className="notice bad" role="alert" data-testid="issue-error"><Icon name="warning" /><span>{refused.message}</span></div>
      )}
      <span className="sr-only" role="status">{sending ? t(`${P}issuing`) : ''}</span>
      <div className="modal-actions">
        <button type="button" className="btn" onClick={onCancel} disabled={sending}>{t('common.cancel')}</button>
        <button type="submit" className="btn primary" disabled={sending} aria-busy={sending ? 'true' : undefined} data-testid="issue-submit">
          <Icon name="refresh" />{t(`${P}renewAction`)}
        </button>
      </div>
    </form>
  )
}
