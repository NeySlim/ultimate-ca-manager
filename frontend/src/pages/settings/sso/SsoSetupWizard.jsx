/**
 * An identity provider connected in one dialog of five steps: type and preset, the values exchanged
 * with the provider (saved disabled, then tested), a real trial on the saved provider, the roles taken
 * from the groups the trial received, then the activation. Each step saves through the routes the full
 * form uses; closing keeps what was saved and the page's `resume` brings the wizard back to it.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { WizardDialog, useWizardRun } from '../../../components/atelier/WizardDialog'
import { TestVerdict } from '../../../components/atelier/TestVerdict'
import { Btn } from '../../../components/atelier/Btn'
import { Facts, RecordList } from '../../../components/atelier/Detail'
import { ChoiceField, Input, Notice, Select, ToggleSwitch } from '../../../components/atelier/Form'
import { ssoService, rolesService } from '../../../services'
import { isConnectionTestFailure, testFailureReason } from '../../../services/connectionTest'
import { secretInputProps, secretRequiredForTarget } from '../../../lib/secretTarget'
import { uniqueLabel } from '../../../lib/uniqueLabel'
import CopyableUrl from '../CopyableUrl'
import RoleMappingEditor from '../RoleMappingEditor'
import SsoOAuth2ConnectionFields from './SsoOAuth2ConnectionFields'
import SsoSamlIdpFields from './SsoSamlIdpFields'
import SsoLdapConnectionFields from './SsoLdapConnectionFields'
import SignInTestPanel from './SignInTestPanel'
import SignInTestReport from './SignInTestReport'
import MappingTestResult from './MappingTestResult'
import ProvisioningNotice from './ProvisioningNotice'
import { initialSsoForm, ssoPayload, SSO_SECRET_TARGETS } from './ssoProviderPayload'
import { NO_AUTO_CREATE_PRESETS, applyLdapDirectory, applyOAuth2Preset, composeEntraUrls, entraTemplates, isTenantGuid } from './ssoPresets'

const P = 'sso.wizard.'
const TYPES = ['oauth2', 'saml', 'ldap']
const LAST = 4
// A group the trial report cut (diagnostics.VALUE_LENGTH): its key would never match
const CUT_LENGTH = 64

const PRESETS = {
  oauth2: [{ value: 'azure', name: 'Microsoft Entra ID' }, { value: 'google', name: 'Google' },
    { value: 'github', name: 'GitHub' }, { value: 'custom', name: 'OpenID Connect', labelKey: 'presetOther' }],
  saml: [{ value: 'metadata', name: 'SAML', labelKey: 'samlMetadata' }, { value: 'manual', name: 'SAML', labelKey: 'samlManual' }],
  ldap: [{ value: 'ad', name: 'Active Directory' }, { value: 'openldap', name: 'OpenLDAP' },
    { value: 'custom', name: 'LDAP', labelKey: 'ldapOther' }],
}
const DEFAULT_PRESET = { oauth2: 'custom', saml: 'metadata', ldap: 'custom' }

// What the exchange step sends: the connection of its type; a creation adds the defaults of the rest
const EXCHANGE_KEYS = {
  oauth2: ['oauth2_client_id', 'oauth2_client_secret', 'oauth2_auth_url', 'oauth2_token_url', 'oauth2_userinfo_url',
    'oauth2_scopes', 'oauth2_issuer', 'oauth2_jwks_uri', 'id_token_verify', 'oauth2_verify_ssl', 'oauth2_ca_bundle'],
  saml: ['saml_metadata_url', 'saml_entity_id', 'saml_sso_url', 'saml_slo_url', 'saml_certificate', 'saml_verify_ssl', 'saml_ca_bundle'],
  ldap: ['ldap_server', 'ldap_port', 'ldap_use_ssl', 'ldap_start_tls', 'ldap_verify_ssl', 'ldap_ca_bundle', 'ldap_bind_dn',
    'ldap_bind_password', 'ldap_base_dn', 'ldap_user_filter', 'ldap_username_attr', 'ldap_email_attr', 'ldap_fullname_attr',
    'ldap_uid_attr', 'account_status_attr', 'ldap_group_filter', 'ldap_group_member_attr', 'ldap_group_base_dn', 'ldap_nested_groups'],
}
const CREATE_ONLY = {
  saml: ['saml_sign_requests', 'saml_sp_cert_source', 'saml_allow_idp_initiated', 'saml_name_id_format'],
}
const CREATE_COMMON = ['default_role', 'auto_create_users', 'auto_update_users', 'sync_role_on_login', 'attribute_mapping', 'role_mapping']

const sameId = (a, b) => a != null && b != null && Number(a) === Number(b)
const dataOf = (res) => res?.data ?? res
const pick = (obj, keys) => Object.fromEntries(keys.filter((k) => Object.hasOwn(obj, k)).map((k) => [k, obj[k]]))
const same = (a, b) => JSON.stringify(a ?? {}) === JSON.stringify(b ?? {})
const presetName = (type, preset) => (PRESETS[type].find((p) => p.value === preset) || PRESETS[type][0]).name
const isCutGroup = (group) => typeof group === 'string' && group.endsWith('…') && [...group].length === CUT_LENGTH

function withPreset(form, type, from, to, fresh) {
  if (type === 'oauth2') {
    const out = applyOAuth2Preset(form, from, to)
    // Anyone with an account there could sign in: a new provider of these starts without account creation
    return fresh ? { ...out, auto_create_users: !NO_AUTO_CREATE_PRESETS.includes(to) } : out
  }
  if (type === 'ldap') return applyLdapDirectory(form, to)
  return form
}

export default function SsoSetupWizard({ type: openType, providers = [], resume = {}, onResume, onClose, onFullForm }) {
  const { t } = useTranslation()
  const kept = providers.find((p) => sameId(p.id, resume.providerId)) || null

  const [provider, setProvider] = useState(kept)
  const providerId = provider?.id ?? null
  const [type, setType] = useState(kept?.provider_type || resume.type || openType || 'oauth2')
  const [preset, setPreset] = useState(resume.preset || DEFAULT_PRESET[type])
  const [applied, setApplied] = useState(kept ? { type, preset } : null)
  const [form, setForm] = useState(() => (kept ? initialSsoForm(kept) : null))
  // The form as last saved: what a saved secret was saved for
  const [savedForm, setSavedForm] = useState(form)
  const [nameTouched, setNameTouched] = useState(!!kept)
  const [step, setStep] = useState(() => {
    const s = Math.min(Math.max(Number(resume.step ?? (kept ? 1 : 0)) || 0, 0), LAST)
    return kept ? s : 0
  })
  const { busy, error, setError, run, requestClose } = useWizardRun()
  const [carried, setCarried] = useState(null)
  const [verdict, setVerdict] = useState(null)
  const [foundNote, setFoundNote] = useState('')
  const [tenant, setTenant] = useState('')
  const [spInfo, setSpInfo] = useState(null)
  const [report, setReport] = useState(resume.report || null)
  const [liveReport, setLiveReport] = useState(false)
  // The report predates the role rules or their sync: it cannot show a role change they bring
  const [reportBeforeRoles, setReportBeforeRoles] = useState(!!resume.reportBeforeRoles)
  const [untested, setUntested] = useState(!!resume.untested)
  const [ldapUser, setLdapUser] = useState(resume.ldapUser || '')
  const [ldapResult, setLdapResult] = useState(resume.ldapResult || null)
  const [customRoles, setCustomRoles] = useState([])
  const [confirmed, setConfirmed] = useState(false)
  const [activated, setActivated] = useState(false)

  const sso = type !== 'ldap'

  // Custom role names offered in the rules; the list stays empty if the user cannot read roles
  useEffect(() => {
    let cancelled = false
    Promise.resolve(rolesService.listRoles())
      .then((res) => { if (!cancelled) setCustomRoles((res?.data || []).filter((r) => !r.is_system).map((r) => r.name).filter(Boolean)) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [])

  // The SAML values to declare are the server's (its configured origin), read once the step shows
  useEffect(() => {
    if (type !== 'saml' || step !== 1 || spInfo) return
    let cancelled = false
    Promise.resolve(ssoService.getSamlSpInfo())
      .then((res) => { if (!cancelled) setSpInfo(dataOf(res) || {}) })
      .catch(() => { if (!cancelled) setSpInfo({}) })
    return () => { cancelled = true }
  }, [type, step, spInfo])

  // A confirmation given for one trial is not one for the next
  useEffect(() => { setConfirmed(false) }, [report, ldapResult])

  const goTo = (next, note = null) => {
    setError('')
    setVerdict(null)
    setCarried(note)
    // The trial panel comes back empty: a report still valid is shown by the wizard
    setLiveReport(false)
    setStep(next)
    onResume?.({ step: next })
  }
  const close = () => requestClose(onClose)
  const change = (field, value) => {
    if (field === 'name') setNameTouched(true)
    setForm((f) => ({ ...f, [field]: value }))
  }
  const takenBy = (ty) => providers.find((p) => p.provider_type === ty && !sameId(p.id, providerId))
  const roleOptions = [
    { value: 'admin', label: t('common.admin') },
    { value: 'operator', label: t('common.operator') },
    { value: 'auditor', label: t('common.auditor') },
    { value: 'viewer', label: t('common.viewer') },
    { value: 'none', label: t('common.noAccess') },
  ]
  const roleName = (role) => (role === 'none' ? t('common.noAccess') : t(`common.${role}`))

  // ── Step 1: type and preset (saves nothing) ──
  const pickType = (ty) => {
    setType(ty)
    setPreset(applied?.type === ty ? applied.preset : DEFAULT_PRESET[ty])
  }

  const nextType = () => {
    setError('')
    if (providerId == null && takenBy(type)) { setError(t(`${P}typeTaken`)); return }
    let f = form
    let from = applied?.preset
    if (!f || f.provider_type !== type) { f = initialSsoForm(null, type); from = null }
    if (!applied || applied.type !== type || applied.preset !== preset) {
      f = withPreset(f, type, from, preset, providerId == null)
      if (preset !== 'azure') setTenant('')
    }
    // Unique against every provider but the wizard's own, which already holds its name
    if (!nameTouched) {
      f = { ...f, name: uniqueLabel(presetName(type, preset), providers.filter((p) => !sameId(p.id, providerId)).map((p) => p.name)) }
    }
    setForm(f)
    setApplied({ type, preset })
    onResume?.({ type, preset })
    goTo(1)
  }

  // ── Step 2: exchange (creates or updates, then tests) ──
  const [secretKey, targetFields] = SSO_SECRET_TARGETS[type] || []
  const secretTarget = secretKey && provider && savedForm ? {
    saved: savedForm, current: form, fields: targetFields,
    secret: form?.[secretKey], secretSaved: Boolean(provider[secretKey]),
  } : null
  const entra = type === 'oauth2' && preset === 'azure'
  const tenantBad = !!tenant.trim() && !isTenantGuid(tenant)

  const pickTenant = (value) => {
    setTenant(value)
    // The three {tenant} values follow the field: composed from a GUID, back to {tenant} otherwise
    setForm((f) => ({ ...f, ...(composeEntraUrls(value) || entraTemplates()) }))
  }

  const exchangeProblem = () => {
    if (!form.name?.trim()) return t(`${P}nameRequired`)
    if (type === 'oauth2' && ['oauth2_auth_url', 'oauth2_token_url', 'oauth2_issuer'].some((k) => (form[k] || '').includes('{tenant}'))) {
      return tenantBad ? t(`${P}tenantNotGuid`) : t(`${P}tenantRequired`)
    }
    if (secretTarget && secretRequiredForTarget(secretTarget)) return t('common.secretRequiredForTarget')
    return ''
  }

  const adopt = (found) => {
    const f = initialSsoForm(found)
    setProvider(found)
    setForm(f)
    setSavedForm(f)
    setNameTouched(true)
    setApplied({ type, preset })
    setTenant('')
    setFoundNote(t(`${P}foundDisabled`, { name: found.name }))
    onResume?.({ providerId: found.id, type })
  }

  const nextExchange = () => run(async () => {
    setVerdict(null)
    const problem = exchangeProblem()
    if (problem) { setError(problem); return }
    // The list read now, not the page's copy: another session may have saved a provider of this type
    const list = dataOf(await ssoService.getProviders()) || []
    const holder = list.find((p) => p.provider_type === type)
    if (holder && !sameId(holder.id, providerId)) {
      // Never written in this click: an enabled one is the full form's, a disabled one is loaded first
      if (holder.enabled) { setError(t(`${P}foundEnabled`, { name: holder.name })); return }
      adopt(holder)
      return
    }
    const payload = ssoPayload(form)
    let current = holder ? provider : null
    if (!current) {
      const body = { ...pick(payload, ['name', ...EXCHANGE_KEYS[type], ...(CREATE_ONLY[type] || []), ...CREATE_COMMON]),
        provider_type: type, enabled: false }
      current = dataOf(await ssoService.createProvider(body))
      onResume?.({ providerId: current.id, type })
    } else {
      // Every value of the step, its secret with its target; never a second creation
      const body = pick(payload, ['name', ...EXCHANGE_KEYS[type]])
      if (!same(payload.attribute_mapping, ssoPayload(savedForm).attribute_mapping)) body.attribute_mapping = payload.attribute_mapping
      current = dataOf(await ssoService.updateProvider(current.id, body)) || current
    }
    setProvider(current)
    setSavedForm(form)
    setFoundNote('')
    // A trial proves the values it ran on: once they are saved again, it no longer counts
    setReport(null)
    setLdapResult(null)
    setLiveReport(false)
    onResume?.({ report: null, ldapResult: null })
    try {
      await ssoService.testProvider(current.id)
    } catch (e) {
      if (!isConnectionTestFailure(e)) throw e
      const reason = testFailureReason(e)
      // A secret this node cannot read is not fixed by going on: no way past it here
      if (reason === 'secret_unreadable') { setError(e.message); return }
      setVerdict({ message: e.message, reason })
      return
    }
    goTo(2, { tone: 'success', text: t(`${P}passed_${type}`) })
  })

  const fetchMetadata = () => run(async () => {
    const meta = dataOf(await ssoService.fetchIdpMetadata(form.saml_metadata_url, {
      provider_id: providerId ?? undefined, verify_ssl: form.saml_verify_ssl, ca_bundle: form.saml_ca_bundle || undefined,
    })) || {}
    setForm((f) => ({
      ...f,
      saml_entity_id: meta.entity_id || f.saml_entity_id,
      saml_sso_url: meta.sso_url || f.saml_sso_url,
      saml_slo_url: meta.slo_url || f.saml_slo_url,
      saml_certificate: meta.certificate || f.saml_certificate,
    }))
    setCarried({ tone: 'success', text: t('sso.metadataFetched') })
  })

  // ── Step 3: trial ──
  const passes = (r) => !!r && r.stage !== 'protocol'
  const trialPassed = sso ? passes(report) : ldapResult?.found === true
  // Skipped and not passed since: the activation asks its confirmation
  const tested = trialPassed && !untested

  const takeReport = (r) => {
    setReport(r)
    setLiveReport(true)
    setReportBeforeRoles(false)
    if (passes(r)) setUntested(false)
    onResume?.({ report: r, reportBeforeRoles: false, ...(passes(r) ? { untested: false } : {}) })
  }

  // A candidate read as groups is saved at once, the whole mapping merged: the trial runs on the saved provider
  const mapCandidate = (field, value) => {
    if (field !== 'attribute_mapping' || providerId == null) return
    const name = Object.keys(value).find((k) => value[k] === 'groups' && form.attribute_mapping?.[k] !== 'groups')
    run(async () => {
      const saved = dataOf(await ssoService.updateProvider(providerId, { attribute_mapping: value }))
      if (saved) setProvider(saved)
      setForm((f) => ({ ...f, attribute_mapping: value }))
      setSavedForm((f) => (f ? { ...f, attribute_mapping: value } : f))
      setCarried({ tone: 'info', text: t(`${P}mappedRetry`, { name }) })
    })
  }

  const tryLdap = () => run(async () => {
    const user = ldapUser.trim()
    setLdapResult(null)
    try {
      await ssoService.testProvider(providerId)
    } catch (e) {
      if (!isConnectionTestFailure(e)) throw e
      const reason = testFailureReason(e)
      setError(t('atelier.wizard.testFailed', { message: e.message }) + (reason && reason !== 'failed' ? ` (${reason})` : ''))
      return
    }
    const result = dataOf(await ssoService.testMapping(providerId, user))
    setLdapResult(result)
    if (result?.found === true) setUntested(false)
    onResume?.({ ldapUser: user, ldapResult: result, ...(result?.found === true ? { untested: false } : {}) })
  })

  const nextTrial = () => {
    setError('')
    if (sso ? !report : !ldapResult) { setError(t(`${P}trialNeeded_${sso ? 'sso' : 'ldap'}`)); return }
    if (!trialPassed) { setError(t(sso ? `${P}trialProtocol` : `${P}trialNotFound`)); return }
    setUntested(false)
    onResume?.({ untested: false })
    goTo(3)
  }

  const skipTrial = () => {
    setUntested(true)
    onResume?.({ untested: true })
    goTo(3)
  }

  // ── Step 4: roles ──
  const received = (sso ? report?.groups : ldapResult?.found && ldapResult.groups) || []
  const offered = received.filter((g) => !(sso && isCutGroup(g)))
  const cut = received.filter((g) => sso && isCutGroup(g))
  const moreGroups = sso ? report?.groups_more || 0 : 0

  const addRule = (group) => change('role_mapping', { ...(form.role_mapping || {}), [group]: 'viewer' })

  const nextRoles = () => run(async () => {
    const payload = ssoPayload(form)
    const body = { role_mapping: payload.role_mapping, default_role: form.default_role,
      auto_create_users: form.auto_create_users, sync_role_on_login: form.sync_role_on_login }
    if (!same(payload.attribute_mapping, ssoPayload(savedForm).attribute_mapping)) body.attribute_mapping = payload.attribute_mapping
    const saved = dataOf(await ssoService.updateProvider(providerId, body))
    if (saved) setProvider(saved)
    // Rules or their sync changed after the trial, sync on: the trial no longer tells the roles; a new trial lifts it
    const rolesMoved = !savedForm?.sync_role_on_login || form.default_role !== savedForm?.default_role
      || !same(payload.role_mapping, ssoPayload(savedForm).role_mapping)
    if (sso && report && form.sync_role_on_login && rolesMoved) {
      setReportBeforeRoles(true)
      onResume?.({ reportBeforeRoles: true })
    }
    setSavedForm(form)
    let note = null
    // LDAP: the same user read again under these rules, its verdict shown at the activation
    if (!sso && ldapResult && ldapUser.trim()) {
      try {
        const result = dataOf(await ssoService.testMapping(providerId, ldapUser.trim()))
        setLdapResult(result)
        onResume?.({ ldapResult: result })
      } catch (e) {
        if (!isConnectionTestFailure(e)) throw e
        setLdapResult(null)
        onResume?.({ ldapResult: null })
        note = { tone: 'warn', text: t('atelier.wizard.testFailed', { message: e.message }) }
      }
    }
    goTo(4, note)
  })

  // ── Step 5: activation ──
  const shown = provider || {}
  const rules = Object.entries(shown.role_mapping || {}).filter(([k, v]) => k && v).length
  const demoted = sso && report?.role_change?.[0] === 'admin' && report.role_change[1] !== 'admin'
  // The last active administrator keeps the role: the sync skips the demotion, said for information
  const keptLastAdmin = sso && report?.role_change_skipped === 'last_active_admin'
  const reasons = [
    demoted && { tone: 'bad', text: t(`${P}demote`, { username: report.account?.username || report.identity?.username || '', from: roleName(report.role_change[0]), role: roleName(report.role_change[1]) }) },
    !tested && { tone: 'warn', text: t(`${P}confirmUntested`) },
    (sso ? reportBeforeRoles : true) && shown.sync_role_on_login && { tone: 'warn', text: t(`${P}confirmLdapSync`) },
    rules === 0 && { tone: 'warn', text: shown.default_role && shown.auto_create_users
      ? t(`${P}confirmAnyone`, { name: shown.name || form?.name || '', role: roleName(shown.default_role) })
      : t(`${P}confirmNoRules`) },
  ].filter(Boolean)
  const mustConfirm = reasons.length > 0

  const activate = () => run(async () => {
    const fresh = dataOf(await ssoService.getProvider(providerId)) || {}
    let saved = fresh
    // Set, never toggled: a second click or a stale screen cannot turn it off
    if (!fresh.enabled) saved = dataOf(await ssoService.updateProvider(providerId, { enabled: true })) || { ...fresh, enabled: true }
    setProvider(saved)
    setActivated(true)
    setCarried({ tone: 'success', text: t(fresh.enabled ? `${P}alreadyEnabled` : `${P}activated`, { name: saved.name || form?.name || '' }) })
  })

  const proof = () => {
    if (!tested) return t(`${P}proofNone`)
    if (!sso) return t(`${P}proofLdap`, { username: ldapUser.trim() })
    const username = report.identity?.username || ''
    return report.verdict === 'accepted' ? t(`${P}proofAccepted`, { username }) : t(`${P}proofAccount`, { username })
  }

  // ── Render ──
  const callbackUrl = `${window.location.origin}/api/v2/sso/callback/oauth2`
  const origin = window.location.origin
  const secretProps = secretTarget ? secretInputProps(t, secretTarget) : {}
  const stepLabels = [t(`${P}stepType`), t(`${P}stepExchange`), t(`${P}stepTrial`), t(`${P}stepRoles`), t(`${P}stepActivate`)]
  const intros = [t(`${P}intro0`), t(`${P}intro1_${type}`), t(`${P}intro2_${sso ? 'sso' : 'ldap'}`), t(`${P}intro3`), t(`${P}intro4`)]

  const renderType = () => (
    <div className="form-fields">
      {/* The step title already says « Type »: the choice keeps its name for assistive technology only */}
      <ChoiceField name="sso-wizard-type" legend={<span className="sr-only">{t(`${P}typeLegend`)}</span>} value={type} onChange={pickType}
        disabled={busy || providerId != null}
        options={TYPES.map((ty) => ({ value: ty, label: t(`${P}type_${ty}`), disabled: !!takenBy(ty),
          hint: takenBy(ty) ? t(`${P}typeTaken`) : undefined }))} />
      {providerId != null && <small className="field full">{t(`${P}typeLocked`)}</small>}
      <ChoiceField name="sso-wizard-preset" legend={t(`${P}preset_${type}`)} value={preset} onChange={setPreset} disabled={busy}
        options={PRESETS[type].map((p) => ({ value: p.value, label: p.labelKey ? t(`${P}${p.labelKey}`) : p.name }))} />
      <p className="field full">
        <button type="button" className="text-link" data-testid="sso-wizard-full-form" onClick={() => onFullForm?.(type, provider)}>{t(`${P}fullForm`)}</button>
        <small>{t(`${P}fullFormHint`)}</small>
      </p>
    </div>
  )

  const declare = () => {
    if (type === 'oauth2') {
      return <div className="field full wizard-url"><RecordList><CopyableUrl label={t('sso.redirectUri')} value={callbackUrl} /></RecordList></div>
    }
    if (type === 'saml') {
      return (
        <>
          {spInfo && spInfo.origin_configured === false && <Notice tone="warn">{t('sso.spOriginNotConfigured')}</Notice>}
          <div className="field full wizard-url" data-testid="sso-wizard-sp">
            <RecordList>
              <CopyableUrl label={t('sso.spMetadataXml')} value={spInfo?.metadata_url || `${origin}/api/v2/sso/saml/metadata`} description={t('sso.spMetadataXmlDesc')} />
              <CopyableUrl label={t('sso.spEntityId')} value={spInfo?.entity_id || `${origin}/api/v2/sso`} />
              <CopyableUrl label={t('sso.acsUrl')} value={spInfo?.acs_url || `${origin}/api/v2/sso/callback/saml`} description={t('sso.acsUrlDesc')} />
              <CopyableUrl label={t('sso.spSloUrl')} value={spInfo?.slo_url || `${origin}/api/v2/sso/callback/saml`} />
            </RecordList>
          </div>
        </>
      )
    }
    return <p className="field full small muted">{t(`${P}ldapNothing`)}</p>
  }

  const renderExchange = () => (
    <div className="form-fields">
      <Input id="sso-wizard-name" full label={t('common.providerName')} required value={form.name} onChange={(e) => change('name', e.target.value)} />
      {foundNote && <Notice role="status">{foundNote}</Notice>}
      <h4 className="wizard-block">{t(`${P}declare`)}</h4>
      {declare()}
      <h4 className="wizard-block">{t(`${P}copy`)}</h4>
      {type === 'oauth2' && (
        <SsoOAuth2ConnectionFields formData={form} handleChange={change} provider={provider} secretProps={secretProps} oauth2Preset={preset}>
          {entra && (
            <>
              <Input id="sso-wizard-tenant" full mono label={t(`${P}tenantId`)} value={tenant} onChange={(e) => pickTenant(e.target.value)}
                placeholder="00000000-0000-0000-0000-000000000000" hint={t(`${P}tenantHint`)} error={tenantBad ? t(`${P}tenantNotGuid`) : undefined} />
            </>
          )}
        </SsoOAuth2ConnectionFields>
      )}
      {type === 'saml' && (
        <SsoSamlIdpFields formData={form} handleChange={change} fetchingMetadata={busy} fetchIdpMetadata={fetchMetadata} metadata={preset === 'metadata'} />
      )}
      {type === 'ldap' && (
        <>
          <SsoLdapConnectionFields part="connection" formData={form} handleChange={change} provider={provider} secretProps={secretProps} />
          <h4 className="wizard-block">{t('sso.userSearchSection')}</h4>
          <SsoLdapConnectionFields part="users" formData={form} handleChange={change} />
          <h4 className="wizard-block">{t(`${P}groupSearch`)}</h4>
          <SsoLdapConnectionFields part="groups" formData={form} handleChange={change} />
        </>
      )}
    </div>
  )

  const renderTrial = () => (
    <div className="form-fields">
      {sso ? (
        <>
          <SignInTestPanel provider={provider} dirty={false} formData={form} handleChange={mapCandidate} onReport={takeReport} mapWrites />
          {report && !liveReport && <SignInTestReport report={report} formData={form} handleChange={mapCandidate} mapWrites />}
        </>
      ) : (
        <>
          <div className="settings-test">
            <Input id="sso-wizard-ldap-user" label={t(`${P}trialUser`)} value={ldapUser} onChange={(e) => setLdapUser(e.target.value)}
              placeholder={t('sso.testMappingUserPlaceholder')} />
            <Btn icon="users" id="sso-wizard-ldap-try" onClick={tryLdap} disabled={busy || !ldapUser.trim() || undefined}>{t(`${P}trialRun`)}</Btn>
          </div>
          {ldapResult ? <MappingTestResult result={ldapResult} /> : <Notice>{t('sso.testMappingNotChecked')}</Notice>}
        </>
      )}
      <p className="field full">
        <button type="button" className="text-link" id="sso-wizard-skip" onClick={skipTrial} disabled={busy || undefined}>{t(`${P}skipTrial`)}</button>
      </p>
    </div>
  )

  const noGroups = () => {
    if (sso && !report) return <small>{t(`${P}noGroupsUntested`)}</small>
    if (!sso && !ldapResult?.found) return <small>{t(`${P}noGroupsUntested`)}</small>
    if (type === 'oauth2') return <small>{t(`${P}noGroups_oauth2`)}</small>
    if (type === 'saml') {
      return (
        <small>
          {report?.candidates?.length ? t(`${P}noGroups_samlCandidates`, { names: report.candidates.join(', ') }) : t(`${P}noGroups_saml`)}{' '}
          <button type="button" className="text-link" onClick={() => goTo(2)}>{t(`${P}toTrial`)}</button>
        </small>
      )
    }
    return (
      <small>
        {t(`${P}noGroups_ldap`)}{' '}
        <button type="button" className="text-link" onClick={() => goTo(1)}>{t(`${P}toExchange`)}</button>
      </small>
    )
  }

  const renderRoles = () => (
    <div className="form-fields">
      <div className="field full" data-testid="sso-wizard-groups">
        <span id="sso-wizard-groups-label">{t(`${P}groupsReceived`)}</span>
        {offered.length > 0 ? (
          <ul className="row-actions wizard-groups" aria-labelledby="sso-wizard-groups-label">
            {offered.map((g) => (
              <li key={g} className="row-actions">
                <span className="chip">{g}</span>
                <Btn icon="plus" tone="quiet" aria-label={t(`${P}addRuleFor`, { group: g })}
                  disabled={Object.hasOwn(form.role_mapping || {}, g) || undefined} onClick={() => addRule(g)}>{t(`${P}addRule`)}</Btn>
              </li>
            ))}
          </ul>
        ) : cut.length === 0 && noGroups()}
        {cut.length > 0 && (
          <small>{t(`${P}groupCut`)}{' '}{cut.map((g) => <span key={g} className="chip">{g}</span>)}</small>
        )}
        {moreGroups > 0 && <small>{t(`${P}groupsMore`, { number: moreGroups })}</small>}
      </div>
      <RoleMappingEditor legend={t('sso.roleMapping')} hint={t('sso.roleMappingHelp')}
        value={form.role_mapping} onChange={(v) => change('role_mapping', v)}
        keyLabel={t('sso.externalGroup')} keyPlaceholder="e.g., pki-admins" roleOptions={roleOptions} customRoles={customRoles} />
      <ProvisioningNotice formData={form} />
      <Select id="sso-wizard-default-role" label={t('sso.defaultRole')} value={form.default_role} onChange={(v) => change('default_role', v)}
        options={[{ value: '', label: t(`${P}defaultRoleNone`) }, ...roleOptions]} />
      <ToggleSwitch checked={form.auto_create_users} onChange={(v) => change('auto_create_users', v)} label={t(`${P}autoCreate`)} />
      <ToggleSwitch checked={form.sync_role_on_login} onChange={(v) => change('sync_role_on_login', v)} label={t(`${P}syncRole`)} />
      {form.sync_role_on_login && <Notice tone="warn">{t(`${P}syncWarning`)}</Notice>}
    </div>
  )

  const renderActivate = () => (
    <div className="form-fields">
      <div className="field full">
        <Facts items={[
          [t('common.type'), t(`${P}type_${type}`)],
          [t('common.providerName'), shown.name || form?.name],
          [t(`${P}summaryProof`), proof()],
          [t(`${P}summaryRules`), String(rules)],
          [t('sso.defaultRole'), shown.default_role ? roleName(shown.default_role) : t(`${P}defaultRoleNone`)],
          [t(`${P}summarySync`), shown.sync_role_on_login ? t('common.yes') : t('common.no')],
        ]} />
      </div>
      {sso ? (
        <>
          <p className="field full small muted">{t(`${P}retryTrial`)}</p>
          <SignInTestPanel provider={provider} dirty={false} formData={form} handleChange={mapCandidate} onReport={takeReport} mapWrites />
        </>
      ) : ldapResult && <MappingTestResult result={ldapResult} />}
      {keptLastAdmin && <Notice role="status">{t(`${P}keptLastAdmin`, { username: report.account?.username || report.identity?.username || '', role: roleName(report.mapped_role) })}</Notice>}
      {reasons.map((r) => <Notice key={r.text} tone={r.tone} role="status">{r.text}</Notice>)}
      {mustConfirm && (
        <label className="checkbox-line field full">
          <input type="checkbox" id="sso-wizard-confirm" checked={confirmed} disabled={busy || activated || undefined}
            onChange={(e) => setConfirmed(e.target.checked)} />
          {t(`${P}confirm`)}
        </label>
      )}
      <div className="field full">
        <Btn tone="primary" write icon="check" id="sso-wizard-activate" onClick={activate}
          disabled={busy || activated || (mustConfirm && !confirmed) || undefined}>{t(`${P}activate`)}</Btn>
      </div>
    </div>
  )

  const problem = step === 1 && verdict && (
    <TestVerdict message={verdict.message} busy={busy} onFix={() => setVerdict(null)} onContinue={() => goTo(2)}>
      {verdict.reason && verdict.reason !== 'failed' ? ` (${verdict.reason})` : ''}
    </TestVerdict>
  )

  const bodies = [renderType, renderExchange, renderTrial, renderRoles, renderActivate]
  const nexts = [nextType, nextExchange, nextTrial, nextRoles]

  return (
    <WizardDialog title={t(`${P}title`)} testId="sso-wizard" steps={stepLabels} step={step} progressLabel={t(`${P}progress`)}
      busy={busy} onGo={(i) => goTo(i)} onClose={close} titleId="sso-wizard-step-title" intro={intros[step]}
      carried={carried?.text} carriedTone={carried?.tone || 'warn'}
      error={error} errorId="sso-wizard-error" problem={problem} problemKeys={[verdict]} problemTestId="sso-wizard-problem"
      keptNote={step === LAST && !activated ? t(`${P}keptDisabled`) : true}
      onPrevious={() => goTo(step - 1)} onNext={nexts[step]} nextId="sso-wizard-next"
      onFinish={close} finishId="sso-wizard-finish" finishDisabled={!activated}>
      {bodies[step]()}
    </WizardDialog>
  )
}
