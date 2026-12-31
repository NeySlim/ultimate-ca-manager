/**
 * The settings of the SCEP server: the service and its default CA, then approval, challenge and message checks.
 * `edits` are the values changed and not yet saved: the view asks before it is left with them.
 */
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SettingsView, SkeletonPanel } from '../../components/atelier'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { changedBody, useEdits } from '../../hooks/useSaveParts'
import { scepPickerCas, unlistedScepPickerCas, withLevels } from '../../lib/caSelection'
import { extractData } from '../../lib/utils'
import { scepService } from '../../services'
import { Notice, soleLegendsOff } from '../protocols/atelierParts'
import CaChallenge from './CaChallenge'

const NO_CA = '__none__'
const formOf = (c) => ({
  enabled: !!c.enabled, ca_id: c.ca_id != null ? String(c.ca_id) : NO_CA, auto_approve: !!c.auto_approve,
  challenge_validity: String(c.challenge_validity), getcacert_chain: !!c.getcacert_chain, plain_http: !!c.plain_http,
  enforce_signing_time: !!c.enforce_signing_time, time_skew_minutes: String(c.time_skew_minutes),
})

const bodyOf = (f) => ({
  ...f, ca_id: f.ca_id === NO_CA ? null : parseInt(f.ca_id, 10),
  challenge_validity: parseInt(f.challenge_validity, 10), time_skew_minutes: parseInt(f.time_skew_minutes, 10),
})

export default function ScepSettingsView({ data, cas }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { hasPermission } = usePermission()
  const { config, reload } = data
  const { edits, setEdits: onEdits, written, settle } = useEdits(config)
  const [errors, setErrors] = useState({})
  const [failed, setFailed] = useState([])
  const [saving, setSaving] = useState(false)
  const [announce, setAnnounce] = useState('')
  const stateRef = useRef(null)
  if (!cas) return <SkeletonPanel label={t('common.loading')} />

  const canEdit = hasPermission('write:scep')
  const saved = { ...formOf(config), ...written }
  const form = { ...saved, ...edits }
  const changed = Object.keys(saved).filter((k) => form[k] !== saved[k])
  const range = config.challenge_validity_range
  const caName = (id) => {
    const ca = cas.find((c) => String(c.id) === String(id))
    return ca?.descr || ca?.name || ca?.common_name || String(id)
  }
  const needsChallenge = (id) => t('scep.autoApproveNeedsCaChallenge', { name: caName(id) })
  const change = (k, v) => {
    onEdits({ ...edits, [k]: v })
    // A CA's missing challenge is cleared by another CA as by turning auto-approval off
    clear(k === 'ca_id' ? [k, 'auto_approve'] : [k])
  }
  const clear = (keys) => setErrors((e) => Object.fromEntries(Object.entries(e).filter(([k]) => !keys.includes(k))))

  const validate = async () => {
    const e = {}
    const hours = Number(form.challenge_validity)
    if (!Number.isInteger(hours) || (range && (hours < range[0] || hours > range[1])) || hours < 1) {
      e.challenge_validity = range ? t('scep.challengeValidityHelp', { min: range[0], max: range[1] }) : t('scep.challengeValidityInvalid')
    }
    const skew = Number(form.time_skew_minutes)
    if (form.enforce_signing_time && (!Number.isInteger(skew) || skew < 1 || skew > 1440)) e.time_skew_minutes = t('scep.timeSkewMinutesHelp')
    if (!Object.keys(e).length && await missingChallenge()) e.auto_approve = needsChallenge(form.ca_id)
    return e
  }
  // Auto-approval turned on, or moved to another CA, needs that CA's challenge (the server checks it again)
  const missingChallenge = async () => {
    if (config.no_challenge_allowed || !form.auto_approve || form.ca_id === NO_CA) return false
    if (saved.auto_approve && form.ca_id === saved.ca_id) return false
    try {
      const states = extractData(await scepService.getChallengeStates()) || []
      return !states.find((s) => String(s.ca_id) === form.ca_id)?.configured
    } catch {
      return false
    }
  }
  const save = async () => {
    if (!canEdit) return false
    const sent = edits
    const e = await validate()
    setErrors(e)
    const wrong = Object.keys(e).length
    if (wrong) {
      setAnnounce(t('scep.fixBeforeSaving', { count: wrong }))
      requestAnimationFrame(() => document.querySelector('#settings-form [aria-invalid="true"]')?.focus())
      return false
    }
    setSaving(true)
    setFailed([])
    try {
      await scepService.updateConfig(changedBody(bodyOf(form), bodyOf(saved)))
      showSuccess(t('messages.success.update.settings'))
      setAnnounce(t('messages.success.update.settings'))
      settle(sent)
      await reload()
      stateRef.current?.focus()
      return true
    } catch (error) {
      const { reason, ca_id: ca } = error?.data?.details || {}
      if (reason === 'scep_challenge_required') setErrors({ auto_approve: needsChallenge(ca ?? form.ca_id) })
      setFailed([t(reason === 'scep_challenge_required' ? 'common.securitySettings' : 'scep.serverSettings')])
      showError(reason === 'scep_challenge_required' ? needsChallenge(ca ?? form.ca_id) : error.message || t('messages.errors.updateFailed.settings'))
      return false
    } finally {
      setSaving(false)
    }
  }

  const unlisted = unlistedScepPickerCas(cas, config.ca_id)
  const off = !canEdit
  const idle = off || !form.enabled
  const box = (key, label, hint, disabled = idle) => ({ key, label: t(label), hint: hint && t(hint), checkbox: true, disabled })
  const sections = [
    {
      id: 'server', label: t('scep.serverSettings'), icon: 'globe',
      groups: [{
        legend: t('scep.serverSettings'),
        fields: [
          box('enabled', 'scep.enableScep', undefined, off),
          {
            key: 'ca_id', label: t('scep.defaultCa'), disabled: off,
            hint: unlisted > 0 ? t('cas.notListedForScep', { count: unlisted }) : undefined,
            options: [[NO_CA, t('common.none')], ...withLevels(t, cas, scepPickerCas(cas, config.ca_id), (ca) => ca.name || ca.subject).map((ca) => [String(ca.id), ca.levelLabel])],
          },
        ],
      }],
      children: form.ca_id !== NO_CA && <CaChallenge caId={Number(form.ca_id)} onChanged={() => { clear(['auto_approve']); reload() }} />,
    },
    {
      id: 'security', label: t('common.securitySettings'), icon: 'lock', desc: t('scep.securityDesc'), error: errors.auto_approve,
      groups: [{
        legend: t('common.securitySettings'),
        fields: [
          box('auto_approve', 'scep.autoApprove', 'scep.autoApproveDesc'),
          {
            key: 'challenge_validity', label: `${t('scep.challengeValidity')} (${t('scep.hours')})`, numeric: true, short: true, disabled: idle,
            hint: range ? t('scep.challengeValidityHelp', { min: range[0], max: range[1] }) : undefined,
          },
          box('getcacert_chain', 'scep.getCaCertChain', 'scep.getCaCertChainHelp'),
          box('plain_http', 'scep.plainHttp', 'scep.plainHttpHelp'),
          box('enforce_signing_time', 'scep.enforceSigningTime'),
          ...(form.enforce_signing_time ? [{ key: 'time_skew_minutes', label: t('scep.timeSkewMinutes'), hint: t('scep.timeSkewMinutesHelp'), numeric: true, short: true, disabled: idle }] : []),
        ],
      }],
      children: form.auto_approve && <>
        <Notice tone="warn" id="scep-auto-approve-warning">{t('scep.autoApproveWarning')}</Notice>
        {config.auto_approve_blocked && form.ca_id === saved.ca_id && <Notice tone="bad" id="scep-auto-approve-blocked">{t('scep.enrollmentRefusedNotice')}</Notice>}
      </>,
    },
  ]
  return (
    <SettingsView sections={soleLegendsOff(sections)} values={form} errors={errors} changed={changed} onChange={change}
      onSave={save} onReset={() => { onEdits({}); setErrors({}) }} saving={saving} failed={failed} announce={announce}
      stateRef={stateRef} tocLabel={t('protocols.sectionsOf', { name: 'SCEP' })} />
  )
}
