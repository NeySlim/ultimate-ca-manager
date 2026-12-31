/**
 * The CA/Browser Forum mode of a CA (#483): its state, default validation type and activation date.
 * Turning it on shows the server's preflight first and cannot be confirmed while a blocker remains;
 * turning it off says why the server keeps it (a TLS subordinate of a CA in the mode).
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { AtelierDialog, Icon, Pill, RecordList, RecordRow, Facts, FactRow, RowAction, Select } from '../atelier'
import { casService } from '../../services'
import { useNotification } from '../../contexts/NotificationContext'
import { formatDate } from '../../lib/utils'
import { VALIDATION_TYPES, brSection, cabfRefusalOf, findingLabel } from '../../lib/cabf'

const SEVERITIES = [['blocker', 'bad'], ['warning', 'warn'], ['info', 'muted']]

// The page where an operator corrects what a finding names; codes absent here have no setting to open
const FIXES = {
  'cabf.protocol_base_url_missing': ['generalSettings', () => '/settings#set-protocol_base_url'],
  'cabf.caa_identity_missing': ['caaIdentity', () => '/acme?tab=config'],
  'cabf.cdp_not_http': ['distribution', (id) => `/crl-ocsp?item=${id}&section=distribution`],
  'cabf.ocsp_not_http': ['distribution', (id) => `/crl-ocsp?item=${id}&section=distribution`],
  'cabf.aia_not_http': ['distribution', (id) => `/crl-ocsp?item=${id}&section=distribution`],
  'cabf.crl_validity': ['crlPublication', (id) => `/crl-ocsp?item=${id}&section=publication`],
  'cabf.crl_publish_interval': ['crlPublication', (id) => `/crl-ocsp?item=${id}&section=publication`],
  'cabf.delta_crl': ['crlPublication', (id) => `/crl-ocsp?item=${id}&section=publication`],
  'cabf.crl_not_published': ['crlPublication', (id) => `/crl-ocsp?item=${id}&section=publication`],
  // The OCSP response validity is a global setting, in the security settings
  'cabf.ocsp_validity': ['securitySettings', () => '/settings?tab=security#set-ocsp_response_validity_hours'],
  'cabf.certificate_hold': ['certificates', (id) => `/certificates?ca_id=${id}`],
  'cabf.weak_key_list_unavailable': ['guide', () => '/guide/cas#cas-debian-weak-key-lists'],
  'cabf.bound_acme': ['acme', () => '/acme?tab=config'],
  'cabf.bound_acme_profile': ['acme', () => '/acme?tab=config'],
  'cabf.bound_acme_devices': ['acme', () => '/acme?tab=devices'],
  'cabf.bound_est': ['est', () => '/est-config'],
  'cabf.bound_est_validity': ['est', () => '/est-config'],
  'cabf.bound_scep': ['scep', () => '/scep-config'],
  'cabf.bound_wstep': ['wstep', () => '/windows'],
  'cabf.bound_tsa': ['tsa', () => '/tsa-config'],
}

const typeLabel = (type) => (type ? type.toUpperCase() : '')

export function CabfModeSection({ ca, parent = null, canWrite = false, onChanged }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showConfirm } = useNotification()
  const [dialog, setDialog] = useState(null)
  const [saving, setSaving] = useState(false)
  // A CA awaiting its certificate has nothing to check yet
  if (ca.pending || ca.status === 'Pending') return null
  const on = !!ca.cabf_mode

  const changed = (updated) => {
    if (updated?.id) onChanged?.(updated)
    window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'ca' } }))
  }

  const turnOff = async () => {
    const ok = await showConfirm(t('cas.cabf.turnOffConfirm'), {
      title: t('cas.cabf.title'), confirmText: t('cas.cabf.turnOff'), variant: 'danger',
    })
    if (!ok) return
    setSaving(true)
    try {
      const res = await casService.update(ca.id, { cabfMode: false })
      showSuccess(t('cas.cabf.turnedOff'))
      changed(res?.data || res)
    } catch (err) {
      // The server's reason: BR 1.1 keeps it on a TLS subordinate of a CA in the mode
      showError(err?.message || t('cas.cabf.changeFailed'))
    } finally {
      setSaving(false)
    }
  }

  // BR 1.1: the server refuses to turn off a TLS subordinate of a CA in the mode
  const keptByParent = on && parent?.cabf_mode
    ? t('cas.cabf.keptByParent', { name: parent.descr || parent.name || '' }) : null
  const action = !canWrite || ca.revoked ? null : on ? (
    <>
      <RowAction onClick={() => setDialog('type')} disabled={saving}>{t('cas.cabf.changeType')}</RowAction>
      <RowAction onClick={turnOff} disabled={saving || !!keptByParent} title={keptByParent || undefined}>
        {t('cas.cabf.turnOff')}
      </RowAction>
    </>
  ) : <RowAction onClick={() => setDialog('on')}>{t('cas.cabf.turnOn')}</RowAction>

  return (
    <section className="ca-side-section cabf-mode" data-testid="cabf-mode">
      <h3 className="section-title">{t('cas.cabf.title')}</h3>
      <Facts>
        <FactRow product label={t('cas.cabf.state')} help={t('cas.cabf.help')}
          state={[on ? 'good' : 'muted', t(on ? 'cas.cabf.on' : 'cas.cabf.off')]} action={action} />
        {on && (
          <FactRow product label={t('cas.cabf.validationType')}
            {...(ca.cabf_validation_type
              ? { value: typeLabel(ca.cabf_validation_type), sub: t(`templates.validation.names.${ca.cabf_validation_type}`) }
              : { absent: '—' })} />
        )}
        {on && (
          <FactRow product label={t('cas.cabf.enabledAt')}
            {...(ca.cabf_enabled_at ? { value: formatDate(ca.cabf_enabled_at) } : { absent: '—' })} />
        )}
      </Facts>
      {keptByParent && (
        <p className="notice"><Icon name="help" /><span>{keptByParent}</span></p>
      )}
      {dialog === 'on' && <ActivateDialog ca={ca} onClose={() => setDialog(null)} onDone={changed} />}
      {dialog === 'type' && <TypeDialog ca={ca} onClose={() => setDialog(null)} onDone={changed} />}
    </section>
  )
}

/** One finding of the preflight: its sentence, section and code, and the page that corrects it. */
function FindingRow({ finding, caId, onFix }) {
  const { t } = useTranslation()
  const fix = FIXES[finding.code]
  return (
    <RecordRow title={findingLabel(finding, t)}
      meta={<>{brSection(finding.section) && <span className="mono cabf-section">{brSection(finding.section)}</span>}<span className="mono">{finding.code}</span></>}
      action={fix ? <button type="button" className="text-link" onClick={() => onFix(fix[1](caId))}>{t(`cas.cabf.fix.${fix[0]}`)}</button> : null} />
  )
}

/** The findings grouped by severity, blockers first, as the server sorted them. */
export function CabfFindings({ findings, caId, onFix }) {
  const { t } = useTranslation()
  return SEVERITIES.map(([severity]) => {
    const list = findings.filter((f) => f.severity === severity)
    if (!list.length) return null
    return (
      <section key={severity} className="cabf-findings" style={{ marginTop: 16 }}>
        <h3 className="section-title">{t(`settings.fipsPreflight.severity.${severity}`)}</h3>
        <RecordList>
          {list.map((f, i) => <FindingRow key={`${f.code}-${i}`} finding={f} caId={caId} onFix={onFix} />)}
        </RecordList>
      </section>
    )
  })
}

function ActivateDialog({ ca, onClose, onDone }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { showSuccess } = useNotification()
  const [report, setReport] = useState(null)
  const [error, setError] = useState('')
  const [refused, setRefused] = useState(null)
  const [type, setType] = useState(ca.cabf_validation_type || 'dv')
  const [saving, setSaving] = useState(false)
  const live = useRef(true)

  useEffect(() => {
    live.current = true
    // The first preflight may download the Debian weak key lists: it can take a while
    Promise.resolve().then(() => casService.cabfPreflight(ca.id))
      .then((res) => { if (live.current) setReport(res?.data ?? res) })
      .catch((err) => { if (live.current) setError(err?.message || t('cas.cabf.checkFailed')) })
    return () => { live.current = false }
  }, [ca.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const findings = refused || report?.findings || []
  const canEnable = !!report?.can_enable && !refused
  const counts = Object.fromEntries(SEVERITIES.map(([s]) => [s, findings.filter((f) => f.severity === s).length]))
  const before = report?.issued_before_activation

  const fix = (path) => { onClose(); navigate(path) }
  const close = () => { if (!saving) onClose() }

  const confirm = async () => {
    setSaving(true)
    try {
      const res = await casService.update(ca.id, { cabfMode: true, cabfValidationType: type })
      showSuccess(t('cas.cabf.turnedOn'))
      onDone(res?.data || res)
      onClose()
    } catch (err) {
      // Refused at confirmation (a setting or a node changed since the preflight): its findings here
      const again = err?.data?.details?.findings
      const refusal = cabfRefusalOf(err)
      if (Array.isArray(again) && again.length) setRefused(again)
      else if (refusal) setRefused(refusal.violations.map((v) => ({ ...v, severity: 'blocker' })))
      else setError(err?.message || t('cas.cabf.changeFailed'))
      setSaving(false)
    }
  }

  return (
    <AtelierDialog title={t('cas.cabf.turnOnTitle')} onClose={close} testId="cabf-activate-dialog">
      <p className="event-detail">{t('cas.cabf.intro')}</p>
      {!report && !error && <p className="small muted" role="status" style={{ marginTop: 16 }}>{t('cas.cabf.checking')}</p>}
      {error && <p role="alert" className="field-error" style={{ marginTop: 16 }}><Icon name="warning" /><span>{error}</span></p>}
      {report && (
        <>
          <div className="ca-badges" style={{ marginTop: 16 }} data-testid="cabf-verdict">
            <Pill tone={canEnable ? 'good' : 'bad'} label={t(canEnable ? 'cas.cabf.ready' : 'cas.cabf.blocked')} />
            {SEVERITIES.map(([s, tone]) => (
              <Pill key={s} tone={tone} label={t('table.filterChip', { label: t(`settings.fipsPreflight.severity.${s}`), value: counts[s] })} />
            ))}
            {report.br_version && <span className="muted small">{t('cas.cabf.brVersion', { version: report.br_version })}</span>}
          </div>
          {/* What the confirmation met is a refusal: told as one, and brought into view by the dialog */}
          <div role={refused ? 'alert' : undefined}><CabfFindings findings={findings} caId={ca.id} onFix={fix} /></div>
          {before && before.active > 0 && (
            <p className={before.nonconform ? 'notice warn' : 'notice'} style={{ marginTop: 16 }} data-testid="cabf-issued-before">
              <Icon name={before.nonconform ? 'warning' : 'help'} />
              <span>{t('cas.cabf.issuedBefore', { active: before.active, checked: before.checked, nonconform: before.nonconform })}
                {before.truncated && <> {t('cas.cabf.issuedBeforeSample', { checked: before.checked })}</>}</span>
            </p>
          )}
          {canEnable && (
            <div className="form-fields" style={{ marginTop: 16 }}>
              <Select id="cabf-type" label={t('cas.cabf.validationType')} value={type} onChange={setType} full
                hint={t('cas.cabf.validationTypeHint')}
                options={VALIDATION_TYPES.map((v) => ({ value: v, label: t(`templates.validation.types.${v}`) }))} />
            </div>
          )}
        </>
      )}
      <div className="modal-actions">
        <button type="button" className="btn" onClick={close} disabled={saving || undefined}>{t('common.cancel')}</button>
        <button type="button" className="btn primary" data-write="" data-testid="cabf-confirm" onClick={confirm}
          disabled={!canEnable || saving || undefined}>
          {saving ? t('common.loading') : t('cas.cabf.turnOn')}
        </button>
      </div>
    </AtelierDialog>
  )
}

/** The validation type of a CA in the mode, for certificates whose template names none. */
function TypeDialog({ ca, onClose, onDone }) {
  const { t } = useTranslation()
  const { showSuccess } = useNotification()
  const [type, setType] = useState(ca.cabf_validation_type || 'dv')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const save = async () => {
    setSaving(true)
    try {
      const res = await casService.update(ca.id, { cabfValidationType: type })
      showSuccess(t('cas.cabf.typeChanged'))
      onDone(res?.data || res)
      onClose()
    } catch (err) {
      setError(err?.message || t('cas.cabf.changeFailed'))
      setSaving(false)
    }
  }

  return (
    <AtelierDialog title={t('cas.cabf.validationType')} size="narrow" onClose={() => { if (!saving) onClose() }} testId="cabf-type-dialog">
      <div className="form-fields">
        <Select id="cabf-type-change" label={t('cas.cabf.validationType')} value={type} onChange={setType} full
          hint={t('cas.cabf.validationTypeHint')} data-autofocus=""
          options={VALIDATION_TYPES.map((v) => ({ value: v, label: t(`templates.validation.types.${v}`) }))} />
      </div>
      {error && <p role="alert" className="field-error" style={{ marginTop: 16 }}><Icon name="warning" /><span>{error}</span></p>}
      <div className="modal-actions">
        <button type="button" className="btn" onClick={onClose} disabled={saving || undefined}>{t('common.cancel')}</button>
        <button type="button" className="btn primary" data-write="" onClick={save} disabled={saving || undefined}>{t('common.save')}</button>
      </div>
    </AtelierDialog>
  )
}
