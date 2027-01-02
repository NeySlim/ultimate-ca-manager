/** Creates or edits a signing profile: its name, its certificate and the program it names; the rest folded with its defaults. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Fold, FormModal, Input, LoadCause, Select } from '../../components/atelier'
import { NumberInput } from '../../components/atelier/Form'
import { useNotification } from '../../contexts'
import { certificateKeyLabel } from '../../lib/certificateDetail'
import { CERTIFICATE_REASONS, ISSUE_STATE, TIMESTAMP, certificateName, certificateReason, digestName } from '../../lib/codeSigning'
import { certificateLabel } from '../../lib/utils'
import { codeSigningService } from '../../services'
import { dateOf } from '../admin/adminDates'
import { CheckLine, Notice } from '../protocols/atelierParts'
import { useSigningCertificates } from './useSigningCertificates'

const FILE_TYPES = ['pe', 'msi']
const DIGESTS = ['sha256', 'sha384', 'sha512']
const MAX_QUOTA = 3600
// The defaults of the server (services/code_signing/profiles.py)
const NEW = { name: '', certificate_refid: '', program_name: '', program_url: '', file_types: FILE_TYPES, digest_algorithms: ['sha256'], [TIMESTAMP]: true, hourly_quota: 60 }
const URL_FIELD = /^https?:\/\/\S+$/i

const draftOf = (profile) => (profile
  ? { ...Object.fromEntries(Object.keys(NEW).map((k) => [k, profile[k]])), program_name: profile.program_name || '', program_url: profile.program_url || '' }
  : NEW)

function CheckGroup({ legend, options, value, onChange, error }) {
  const toggle = (id) => onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id])
  return (
    <fieldset className="field full check-group">
      <legend>{legend}</legend>
      {options.map(([id, label]) => <CheckLine key={id} checked={value.includes(id)} onChange={() => toggle(id)}>{label}</CheckLine>)}
      {error && <p className="field-error">{error}</p>}
    </fieldset>
  )
}

export default function ProfileForm({ profile, onClose, onSaved }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showSuccess, showError } = useNotification()
  const { certificates, partial, failure, reload } = useSigningCertificates()
  const [draft, setDraft] = useState(() => draftOf(profile))
  const [tried, setTried] = useState(false)
  // What the server refused, under its field, until that field changes
  const [refused, setRefused] = useState({})
  const [saving, setSaving] = useState(false)
  const set = (field) => (value) => {
    setDraft((d) => ({ ...d, [field]: value }))
    setRefused((r) => ({ ...r, [field]: undefined }))
  }
  const typed = (field) => (e) => set(field)(e.target.value)

  const quota = Number(draft.hourly_quota)
  const wrong = {
    name: !draft.name.trim() && t('codeSigning.errors.name'),
    certificate_refid: !draft.certificate_refid && t('codeSigning.errors.certificate'),
    program_url: draft.program_url.trim() && !URL_FIELD.test(draft.program_url.trim()) && t('codeSigning.errors.url'),
    file_types: !draft.file_types.length && t('codeSigning.errors.oneAtLeast'),
    digest_algorithms: !draft.digest_algorithms.length && t('codeSigning.errors.oneAtLeast'),
    hourly_quota: !(Number.isInteger(quota) && quota >= 1 && quota <= MAX_QUOTA) && t('codeSigning.errors.quota', { max: MAX_QUOTA }),
  }
  const errorOf = (field) => refused[field] || (tried && wrong[field]) || undefined
  const inOptions = tried && (wrong.file_types || wrong.digest_algorithms || wrong.hourly_quota)

  // The certificate in use stays a choice, whatever became of it
  const offered = (certificates || []).map((c) => ({
    value: c.refid, label: `${certificateLabel(c)} · ${certificateKeyLabel(c, t)} · ${t('codeSigning.keyUntil', { date: dateOf(c.valid_to, locale) })}`,
  }))
  const current = profile?.certificate_refid
  if (current && !offered.some((o) => o.value === current)) {
    offered.unshift({ value: current, label: certificateName(profile) })
  }
  const none = certificates && !offered.length
  const cut = partial && !partial.failed && t('codeSigning.partialCertificates', { shown: partial.loaded, total: partial.total })
  const unread = (failure || partial?.failed) && (
    <Notice tone="warn" role="alert">{failure ? <LoadCause error={failure} /> : t('codeSigning.incompleteCertificates')}{' '}<button type="button" className="text-link" onClick={reload}>{t('table.retry')}</button></Notice>
  )

  const submit = async () => {
    setTried(true)
    if (Object.values(wrong).some(Boolean)) return
    setSaving(true)
    const body = {
      ...draft, name: draft.name.trim(), hourly_quota: quota,
      program_name: draft.program_name.trim() || null, program_url: draft.program_url.trim() || null,
    }
    try {
      const { data } = await (profile ? codeSigningService.updateProfile(profile.id, body) : codeSigningService.createProfile(body))
      showSuccess(t(profile ? 'codeSigning.updated' : 'codeSigning.created', { name: body.name }))
      onSaved(data)
    } catch (error) {
      const { reason } = error.data?.details || {}
      if (reason === 'name_taken') setRefused({ name: t('codeSigning.errors.nameTaken') })
      else if (CERTIFICATE_REASONS.includes(reason)) setRefused({ certificate_refid: certificateReason(t, { reason }) })
      else showError(error.message || t('common.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <FormModal open onClose={onClose} title={profile ? t('codeSigning.editProfile', { name: profile.name }) : t('codeSigning.newProfile')} testId="code-signing-form"
      onSubmit={submit} loading={saving} submitLabel={profile ? undefined : t('codeSigning.create')} returnTo={profile ? undefined : 'code-signing-new'}>
      <Input id="cs-name" full label={t('common.name')} value={draft.name} onChange={typed('name')} maxLength={100} error={errorOf('name')}
        placeholder="Releases" hint={t('codeSigning.nameHint')} data-autofocus="" />
      {none ? (
        <div className="field full" id="cs-no-certificate">
          <span>{t('common.certificate')}</span>
          {unread || <Notice tone="warn">{cut || t('codeSigning.noCertificate')}</Notice>}
          <div><Btn icon="plus" write to="/certificates" state={ISSUE_STATE}>{t('codeSigning.steps.certificate.action')}</Btn></div>
        </div>
      ) : (
        <Select id="cs-certificate" full label={t('common.certificate')} value={draft.certificate_refid} onChange={set('certificate_refid')} options={offered}
          placeholder={certificates ? t('codeSigning.chooseCertificate') : failure ? '' : t('common.loading')} disabled={!certificates && !failure}
          hint={t('codeSigning.keyReserved')} hintMode="inline" error={errorOf('certificate_refid')}
          after={unread || (cut && <small>{cut}</small>)} />
      )}
      <Input id="cs-program" label={t('codeSigning.programName')} value={draft.program_name} onChange={typed('program_name')} maxLength={256} hint={t('codeSigning.programHint')} />
      <Input id="cs-url" label={t('codeSigning.programUrl')} value={draft.program_url} onChange={typed('program_url')} placeholder="https://www.example.com" error={errorOf('program_url')} />
      <Fold key={inOptions ? 'open' : 'fold'} id="cs-options" title={t('codeSigning.options')} sub={t('codeSigning.optionsSub')} defaultOpen={!!inOptions}>
        <CheckGroup legend={t('codeSigning.fileTypesLabel')} value={draft.file_types} onChange={set('file_types')} error={errorOf('file_types')}
          options={FILE_TYPES.map((k) => [k, t(`codeSigning.fileTypes.${k}`)])} />
        <CheckGroup legend={t('codeSigning.digests')} value={draft.digest_algorithms} onChange={set('digest_algorithms')} error={errorOf('digest_algorithms')}
          options={DIGESTS.map((d) => [d, digestName(d)])} />
        <div className="field full">
          <CheckLine id="cs-timestamp" checked={draft[TIMESTAMP]} onChange={set(TIMESTAMP)}>{t('codeSigning.timestampFiles')}</CheckLine>
          <small>{t('codeSigning.timestampHint')}</small>
        </div>
        <NumberInput id="cs-quota" label={t('codeSigning.quota')} value={draft.hourly_quota} onChange={typed('hourly_quota')} error={errorOf('hourly_quota')} />
      </Fold>
    </FormModal>
  )
}
