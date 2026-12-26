/**
 * The settings of the time-stamping service: the service, its CA and policy, then what signs the tokens.
 * `edits` are the values changed and not yet saved: the view asks before it is left with them.
 */
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, SettingsView, SkeletonPanel } from '../../components/atelier'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { changedBody, useEdits } from '../../hooks/useSaveParts'
import { pickerCas, unlistedPickerCas, withLevels } from '../../lib/caSelection'
import { certificateLabel } from '../../lib/utils'
import { tsaService } from '../../services'
import { dateTimeOf } from '../admin/adminDates'
import { Notice, soleLegendsOff } from '../protocols/atelierParts'
import SignerForm from './SignerForm'
import { DEFAULT_POLICY_OID, signerWarning } from './tsaState'

const draftOf = (c) => ({
  enabled: !!c.enabled, ca_refid: c.ca_refid || '', policy_oid: c.policy_oid,
  signer_cert_refid: c.signer_cert_refid || '', require_dedicated_cert: !!c.require_dedicated_cert,
})

export default function TsaSettingsView({ config, cas, candidates, onSaved }) {
  const { edits, setEdits: onEdits, written, settle } = useEdits(config)
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showSuccess, showError } = useNotification()
  const { hasPermission } = usePermission()
  const canEdit = hasPermission('write:settings')
  const [saving, setSaving] = useState(false)
  const [failed, setFailed] = useState([])
  const [announce, setAnnounce] = useState('')
  const [generating, setGenerating] = useState(false)
  const stateRef = useRef(null)
  if (!cas) return <SkeletonPanel label={t('common.loading')} />

  const saved = { ...draftOf(config), ...written }
  const draft = { ...saved, ...edits }
  const changed = Object.keys(saved).filter((k) => draft[k] !== saved[k])
  const save = async () => {
    if (!canEdit) return false
    const sent = edits
    setSaving(true)
    setFailed([])
    try {
      // The signer is judged whenever it is sent: an expired one left as it is would refuse the save
      await tsaService.updateConfig(changedBody(draft, saved))
      showSuccess(t('messages.success.update.settings'))
      setAnnounce(t('messages.success.update.settings'))
      // Read again so the resolved signer status (expiry, chain, usability) gates the strict mode
      settle(sent)
      await onSaved()
      stateRef.current?.focus()
      return true
    } catch (error) {
      setFailed([t('tsa.sections.service')])
      showError(error.message || t('messages.errors.updateFailed.settings'))
      return false
    } finally {
      setSaving(false)
    }
  }
  // The server may have selected the certificate it issued: a choice not saved gives way to it
  const issued = () => {
    setGenerating(false)
    const { signer_cert_refid: _former, ...kept } = edits
    onEdits(kept)
    onSaved()
  }

  // config.signer describes what is SAVED: its status counts only for the current selection
  const signerStatus = config.signer && config.signer.refid === draft.signer_cert_refid ? config.signer : null
  // A saved signer no longer offered (revoked, expired) stays an option, not shown as the CA certificate
  const unlistedSigner = saved.signer_cert_refid && !candidates.some((c) => c.refid === saved.signer_cert_refid)
    ? [[saved.signer_cert_refid, (config.signer?.refid === saved.signer_cert_refid && config.signer.subject) || saved.signer_cert_refid]]
    : []
  const selectionUnsaved = Boolean(draft.signer_cert_refid) && !signerStatus && draft.signer_cert_refid !== written.signer_cert_refid
  const dedicatedSignerReady = Boolean(signerStatus?.usable)
  const strictMode = draft.require_dedicated_cert
  const warning = signerWarning(config, strictMode)
  const placeholderPolicy = (draft.policy_oid || DEFAULT_POLICY_OID) === DEFAULT_POLICY_OID
  const off = !canEdit
  const idle = off || !draft.enabled
  const sections = [
    {
      id: 'service', label: t('tsa.sections.service'), icon: 'stamp',
      groups: [{
        legend: t('tsa.sections.service'),
        fields: [
          { key: 'enabled', label: t('tsa.enableTsa'), checkbox: true, disabled: off },
          {
            // A saved CA holds its deletion: it can be cleared with the service off
            key: 'ca_refid', label: t('tsa.signingCA'), disabled: idle && (off || !saved.ca_refid),
            hint: unlistedPickerCas(cas, draft.ca_refid) > 0 ? t('cas.notListedForSigning', { count: unlistedPickerCas(cas, draft.ca_refid) }) : undefined,
            options: [['', t('tsa.selectCA')], ...withLevels(t, cas, pickerCas(cas, draft.ca_refid), (ca) => ca.name || ca.subject).map((ca) => [ca.refid || String(ca.id), ca.levelLabel])],
          },
          { key: 'policy_oid', label: t('tsa.policyOid'), hint: t('tsa.policyOidHelp'), placeholder: DEFAULT_POLICY_OID, disabled: idle, wide: true },
        ],
      }],
      children: placeholderPolicy && <Notice tone="warn" role="alert" id="tsa-policy-warning">{t('tsa.policyPlaceholderWarning')}</Notice>,
    },
    {
      id: 'signer', label: t('tsa.sections.signer'), icon: 'key', desc: t('tsa.signingCertDesc'),
      groups: [{
        legend: t('tsa.signingCert'),
        fields: [
          {
            key: 'signer_cert_refid', label: t('tsa.signingCert'), hint: t('tsa.signingCertHelp'), disabled: idle,
            options: [['', t('tsa.signingCertCa')], ...candidates.map((c) => [c.refid,
              `${certificateLabel(c) || c.subject}${c.key_type ? ` (${c.key_type})` : ''}${c.eku_critical_exclusive ? `: ${t('tsa.signerStrictBadge')}` : ''}`]), ...unlistedSigner],
          },
          {
            key: 'require_dedicated_cert', label: t('tsa.requireDedicatedCert'), checkbox: true,
            hint: dedicatedSignerReady || strictMode ? t('tsa.requireDedicatedCertDesc') : t('tsa.requireDedicatedCertBlocked'),
            // Turning the strict mode on is offered once a usable dedicated signer is saved
            disabled: idle || (!dedicatedSignerReady && !strictMode),
          },
        ],
      }],
      children: (
        <div className="tsa-signer">
          {warning && <Notice tone="warn" role="alert">{t(warning)}</Notice>}
          {selectionUnsaved && <Notice>{t('tsa.signerUnsaved')}</Notice>}
          {signerStatus && (
            <Notice tone={signerStatus.usable ? undefined : 'warn'} icon={signerStatus.usable ? 'check' : 'warning'} id="tsa-signer-status">
              {signerStatus.subject && <><span className="mono">{signerStatus.subject}</span><br /></>}
              {signerStatus.not_after && <><span>{t('tsa.signerExpires')} : {dateTimeOf(signerStatus.not_after, locale)}</span><br /></>}
              {signerStatus.usable ? (
                <>
                  <span>{signerStatus.chain_to_root ? t('tsa.signerChainComplete') : t('tsa.signerChainPartial', { count: signerStatus.chain_len || 0 })}</span><br />
                  <span>{signerStatus.eku_critical_exclusive ? t('tsa.signerEkuStrict') : t('tsa.signerEkuLoose')}</span>
                </>
              ) : <span>{signerStatus.error || t('tsa.signerUnusable')}</span>}
            </Notice>
          )}
          <p className="muted small">{t('tsa.signerGenerateHint')}</p>
          <div className="copy-url">
            <Btn icon="key" id="tsa-generate" write disabled={idle || !hasPermission('write:certificates') || undefined}
              onClick={() => setGenerating(true)}>{t('tsa.signerGenerate')}</Btn>
          </div>
        </div>
      ),
    },
  ]
  return <>
    <SettingsView sections={soleLegendsOff(sections)} values={draft} changed={changed} onChange={(key, value) => onEdits({ ...edits, [key]: value })} onSave={save}
      onReset={() => onEdits({})} saving={saving} failed={failed} announce={announce} stateRef={stateRef}
      tocLabel={t('protocols.sectionsOf', { name: 'TSA' })} />
    {generating && <SignerForm cas={cas} caRefid={draft.ca_refid} onClose={() => setGenerating(false)} onIssued={issued} />}
  </>
}
