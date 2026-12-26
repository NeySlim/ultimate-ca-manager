/**
 * SCEP set up in one dialog: the client (Intune, another MDM, a network device), the Entra app
 * registration for Intune, the profile, then the values to report on the other side. Each step saves
 * with the routes the other views use when Suivant is pressed, so closing keeps it and a reopening
 * picks it up (`resume`, held by the page). Opened on a profile (`sheetId`) it shows the values only.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { WizardDialog, useWizardRun } from '../../components/atelier/WizardDialog'
import { TestVerdict } from '../../components/atelier/TestVerdict'
import { CommandBlock } from '../../components/atelier/CommandBlock'
import { Btn } from '../../components/atelier/Btn'
import { Facts } from '../../components/atelier/Detail'
import { copyRow } from '../../components/atelier/facts'
import { ChoiceField, Input, Notice, SecretInput, Select } from '../../components/atelier/Form'
import { scepService, casService, settingsService } from '../../services'
import { isConnectionTestFailure, testFailureReason } from '../../services/connectionTest'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { useFipsMode } from '../../lib/policyAlgorithms'
import { scepPickerCas, unlistedScepPickerCas, withLevels } from '../../lib/caSelection'
import { secretRequiredForTarget } from '../../lib/secretTarget'
import { uniqueLabel } from '../../lib/uniqueLabel'
import { downloadExport } from '../../lib/exportDownload'
import { dateTimeOf } from '../admin/adminDates'
import { IntuneAppFields } from './IntuneAppForm'
import {
  NAME_MAX, SLUG_PATTERN, chainOf, challengeExpiresAt, clientAuthTemplate, defaultScepCa, raOffered,
  scepTemplateOptions, slugifyName, uniqueProfileName, uniqueSlug,
} from './scepSetup'
import {
  INTUNE_FIELDS, INTUNE_VALUES, ciscoSnippet, httpScepUrl, rootCertificate, scepUrl, templateValues, trustedCertificates,
  isLocalAddress,
} from './scepValues'

const P = 'scep.wizard.'
const TYPES = ['intune', 'mdm', 'device']
const PLATFORMS = ['windows', 'ios']
const EMPTY_APP = { name: '', tenant_id: '', client_id: '', client_secret: '' }
const GUIDE_STEP_2 = 'https://github.com/NeySlim/ultimate-ca-manager/blob/main/docs/integrations/intune-scep.md#step-2-create-the-entra-app-registration'

const sameId = (a, b) => a != null && b != null && String(a) === String(b)
const dataOf = (res) => res?.data ?? res
const caLabel = (ca) => ca?.descr || ca?.name || ca?.common_name || ''
const stepsOf = (type, sheet) => (sheet ? ['values'] : type === 'intune' ? ['client', 'app', 'profile', 'values'] : ['client', 'profile', 'values'])

export default function ScepSetupWizard({
  cas = [], templates = [], resume = {}, onResume, onClose, onFinish, onEditProfile, onOpenConfig, sheetId = null,
}) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showConfirm } = useNotification()
  const { hasPermission } = usePermission()
  const fips = useFipsMode()
  const sheet = sheetId != null
  const { busy, error, setError, run, requestClose } = useWizardRun()
  const tell = (patch) => onResume?.(patch)

  // What the step decides on is read here at the opening, never the page's copy
  const [loaded, setLoaded] = useState(null)
  const [config, setConfig] = useState({})
  const [profiles, setProfiles] = useState([])
  const [apps, setApps] = useState([])
  const [step, setStep] = useState(0)
  const [carried, setCarried] = useState([])

  // Client
  const [type, setType] = useState(TYPES.includes(resume.type) ? resume.type : 'intune')
  const [platforms, setPlatforms] = useState(resume.platforms || { windows: true, ios: false })
  const [enabledNote, setEnabledNote] = useState(false)

  // App registration
  const [appMode, setAppMode] = useState('existing')
  const [appId, setAppId] = useState(null)
  const [appForm, setAppForm] = useState(EMPTY_APP)
  const [createdApp, setCreatedApp] = useState(null)
  const [appVerdict, setAppVerdict] = useState(null)
  const [twinNote, setTwinNote] = useState('')
  const [abandoned, setAbandoned] = useState([])

  // Profile
  const [profileId, setProfileId] = useState(sheet ? sheetId : resume.profileId ?? null)
  const [name, setName] = useState('')
  const [nameTouched, setNameTouched] = useState(false)
  const [slug, setSlug] = useState('')
  const [slugTouched, setSlugTouched] = useState(false)
  const [caId, setCaId] = useState(null)
  const [templateChoice, setTemplateChoice] = useState(null)
  const [raOn, setRaOn] = useState(false)
  const [raRefused, setRaRefused] = useState(false)
  const [challengeMode, setChallengeMode] = useState('generate')
  const [ownChallenge, setOwnChallenge] = useState('')
  const [autoApprove, setAutoApprove] = useState(true)
  const [validity, setValidity] = useState('')
  const [validityMoved, setValidityMoved] = useState(null)

  // Values
  const [challenge, setChallenge] = useState(resume.challenge || null)
  const [base, setBase] = useState(() => window.location.origin)
  const [details, setDetails] = useState({})
  const [httpBase, setHttpBase] = useState(null)
  const [tab, setTab] = useState('windows')

  const keys = stepsOf(type, sheet)
  const stepKey = keys[step] || 'client'
  const profile = profiles.find((p) => sameId(p.id, profileId)) || null

  // ── Opening: the lists, then what a reopening or a profile pre-selects ──
  const begin = (cfg, list, appList) => {
    const kept = list.find((p) => sameId(p.id, sheet ? sheetId : resume.profileId)) || null
    let kind = TYPES.includes(resume.type) ? resume.type : 'intune'
    if (kept) {
      if (sheet || !TYPES.includes(resume.type)) kind = kept.intune_enabled ? 'intune' : sheet ? 'other' : 'mdm'
      setName(kept.name)
      setNameTouched(true)
      setSlug(kept.url_slug)
      setSlugTouched(true)
      setCaId(cas.find((c) => c.refid === kept.ca_refid)?.id ?? null)
      setTemplateChoice(kept.template_id ? String(kept.template_id) : '')
      setRaOn(!!kept.ra_enabled)
      setAutoApprove(!!kept.auto_approve)
      if (sheet && kept.intune_enabled) setPlatforms({ windows: true, ios: true })
    } else {
      setProfileId(null)
      setCaId(defaultScepCa(scepPickerCas(cas, cfg.ca_id), cfg.ca_id)?.id ?? null)
    }
    setType(kind)
    // The app chosen before, then the one created (its test may have failed), the profile's, the most used
    const made = appList.find((a) => sameId(a.id, resume.createdAppId)) || null
    const pick = appList.find((a) => sameId(a.id, resume.appId)) || made || appList.find((a) => sameId(a.id, kept?.intune_app_id))
      || [...appList].sort((a, b) => (b.profile_count || 0) - (a.profile_count || 0))[0]
    setAppId(pick?.id ?? null)
    setAppMode(appList.length ? 'existing' : 'new')
    setCreatedApp(made)
    if (made) setAppForm({ name: made.name, tenant_id: made.tenant_id, client_id: made.client_id, client_secret: '' })
    else setAppForm({ ...EMPTY_APP, name: uniqueLabel('Intune', appList.map((a) => a.name)) })
    setAbandoned(appList.filter((a) => (resume.abandonedIds || []).some((id) => sameId(id, a.id))))
    const order = stepsOf(kind, sheet)
    let at = sheet ? 0 : Math.min(Math.max(Number(resume.step) || 0, 0), order.length - 1)
    if (order[at] === 'values' && !kept) at = order.indexOf('profile')
    setStep(at)
  }

  const load = async () => {
    setLoaded(null)
    try {
      const [c, p, a] = await Promise.all([scepService.getConfig(), scepService.getProfiles(), scepService.getIntuneApps()])
      const cfg = dataOf(c) || {}
      const list = dataOf(p) || []
      const appList = dataOf(a) || []
      setConfig(cfg)
      setProfiles(list)
      setApps(appList)
      begin(cfg, list, appList)
      setLoaded({ ok: true })
    } catch (e) {
      setLoaded({ error: e?.message || '' })
    }
  }
  useEffect(() => { load() }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const ready = !!loaded?.ok

  const goTo = (next, notes = []) => {
    setError('')
    setCarried(notes)
    setAppVerdict(null)
    setRaRefused(false)
    setValidityMoved(null)
    setStep(next)
    tell({ step: next })
  }
  const close = () => requestClose(onClose)

  const keepProfile = (saved) => setProfiles((list) => (list.some((p) => sameId(p.id, saved.id))
    ? list.map((p) => (sameId(p.id, saved.id) ? { ...p, ...saved } : p)) : [...list, saved]))
  const keepApp = (saved) => setApps((list) => (list.some((a) => sameId(a.id, saved.id))
    ? list.map((a) => (sameId(a.id, saved.id) ? { ...a, ...saved } : a)) : [...list, saved]))
  // After a generation the expiry is the server's: the profile read again, never this browser's clock
  const reloadProfile = async (prior) => {
    try {
      const fresh = (dataOf(await scepService.getProfiles()) || []).find((p) => sameId(p.id, prior.id))
      if (fresh) { keepProfile(fresh); return }
    } catch { /* the expiry is left out rather than guessed */ }
    keepProfile({ ...prior, challenge_set: true, challenge_generated_at: null })
  }
  // The resume holds the setup's own challenge: one regenerated from a profile's dock stays in this dialog
  const keepChallenge = (value) => { setChallenge(value); if (!sheet) tell({ challenge: value }) }

  // ── Client ──
  const enableScep = () => run(async () => {
    // A global setting: decided on the settings read again now, never on the copy this dialog holds
    let fresh
    try {
      fresh = dataOf(await scepService.getConfig()) || {}
    } catch (e) {
      setError(t(`${P}configReadFailed`, { message: e?.message || '' })); return
    }
    if (!fresh.enabled) await scepService.updateConfig({ enabled: true })
    setConfig({ ...fresh, enabled: true })
    setEnabledNote(true)
  })

  const nextClient = () => {
    if (type === 'intune' && !platforms.windows && !platforms.ios) { setError(t(`${P}platformsRequired`)); return }
    tell({ type, platforms })
    goTo(1)
  }

  // ── App registration ──
  const appSecretTarget = {
    saved: createdApp, current: appForm, fields: ['tenant_id', 'client_id'],
    secret: appForm.client_secret, secretSaved: !!createdApp?.client_secret_set,
  }

  const passApp = (id, notes = []) => {
    if (createdApp && !sameId(createdApp.id, id) && !abandoned.some((a) => sameId(a.id, createdApp.id))) {
      const next = [...abandoned, createdApp]
      setAbandoned(next)
      tell({ abandonedIds: next.map((a) => a.id) })
    }
    setAppId(id)
    setAppMode('existing')
    setCreatedApp(null)
    tell({ appId: id, createdAppId: null })
    goTo(keys.indexOf('profile'), notes)
  }

  const nextApp = () => run(async () => {
    setAppVerdict(null)
    let id = appId
    let twinSaid = ''
    if (appMode === 'new' || !apps.length) {
      const form = { name: appForm.name.trim(), tenant_id: appForm.tenant_id.trim(), client_id: appForm.client_id.trim() }
      const secret = appForm.client_secret.trim()
      if (!form.name || !form.tenant_id || !form.client_id || (!secret && !createdApp)) { setError(t(`${P}appFieldsRequired`)); return }
      if (secretRequiredForTarget(appSecretTarget)) { setError(t('common.secretRequiredForTarget')); return }
      const twin = apps.find((a) => !sameId(a.id, createdApp?.id)
        && String(a.tenant_id || '').trim() === form.tenant_id && String(a.client_id || '').trim() === form.client_id)
      if (twin) {
        // The registration for this tenant and client exists: it is used, nothing is created
        twinSaid = t(`${P}appTwin`, { name: twin.name })
        setAppMode('existing')
        setAppId(twin.id)
        tell({ appId: twin.id, createdAppId: null })
        id = twin.id
      } else if (createdApp) {
        // Corriger after the creation: the same registration, every value sent again (its secret with its target)
        const saved = dataOf(await scepService.updateIntuneApp(createdApp.id, { ...form, ...(secret ? { client_secret: secret } : {}) }))
        keepApp(saved)
        setCreatedApp(saved)
        id = saved.id
      } else {
        const saved = dataOf(await scepService.createIntuneApp({ ...form, client_secret: secret }))
        keepApp(saved)
        setCreatedApp(saved)
        tell({ createdAppId: saved.id, appId: null })
        id = saved.id
      }
    }
    setTwinNote(twinSaid)
    if (id == null) { setError(t(`${P}appChoose`)); return }
    try {
      await scepService.testIntuneApp({ app_id: id })
    } catch (e) {
      if (!isConnectionTestFailure(e)) throw e
      // A secret this node cannot read is not fixed by retrying: no way past it here
      if (testFailureReason(e) === 'secret_unreadable') { setError(e.message); return }
      setAppVerdict({ id, message: e.message })
      return
    }
    passApp(id, twinSaid ? [twinSaid] : [])
  })

  const deleteAbandoned = async (app) => {
    const confirmed = await showConfirm(t(`${P}abandonedDeleteConfirm`, { name: app.name }), {
      title: t('common.confirmDelete'), confirmText: t('common.delete'), variant: 'danger',
    })
    if (!confirmed) return
    run(async () => {
      await scepService.deleteIntuneApp(app.id)
      const next = abandoned.filter((a) => !sameId(a.id, app.id))
      setAbandoned(next)
      setApps((list) => list.filter((a) => !sameId(a.id, app.id)))
      tell({ abandonedIds: next.map((a) => a.id) })
    })
  }

  // ── Profile ──
  const listed = withLevels(t, cas, scepPickerCas(cas, caId), caLabel)
  const unlisted = unlistedScepPickerCas(cas, caId)
  const ca = cas.find((c) => sameId(c.id, caId)) || null
  const options = scepTemplateOptions(templates, profile?.template_id)
  const templateId = templateChoice ?? (type === 'intune' ? String(clientAuthTemplate(options)?.id ?? '') : '')
  const raShown = raOffered({ type, platforms, ca })
  const { chain, complete } = chainOf(ca, cas)
  const root = complete ? chain[0] : null
  const raOnNow = raShown && raOn && !ca?.cabf_mode
  const nameKey = type === 'intune'
    ? (platforms.windows && platforms.ios ? 'nameIntune' : platforms.windows ? 'nameIntuneWindows' : 'nameIntuneIos')
    : type === 'mdm' ? 'nameMdm' : 'nameDevice'
  const shownName = nameTouched ? name : uniqueProfileName(t(`${P}${nameKey}`), profiles, profileId)
  const shownSlug = slugTouched ? slug : uniqueSlug(slugifyName(shownName), profiles, profileId)
  const range = config.challenge_validity_range || [1, 720]
  const hours = Number(config.challenge_validity) || 24
  const typedHours = validity.trim() === '' ? null : Number(validity)
  const usesChallenge = type !== 'intune'
  // Missing from this operator's list is not outside UCM: only a chain whose top has no parent leaves it
  const missingCa = (upTo) => t(upTo.length && upTo[0].parent_id == null ? `${P}rootOutside` : `${P}caHidden`)
  // The preview takes the form of each value to report (Intune Windows without /pkiclient.exe), named when two
  const intunePlatforms = PLATFORMS.filter((p) => platforms[p])
  const previewForms = type === 'intune' && intunePlatforms.length ? intunePlatforms : ['device']

  const nextProfile = () => run(async () => {
    setRaRefused(false)
    const n = shownName.trim()
    if (!n) { setError(t(`${P}nameRequired`)); return }
    if (!SLUG_PATTERN.test(shownSlug)) { setError(t(`${P}slugInvalid`)); return }
    if (!ca) { setError(t(`${P}caRequired`)); return }
    if (type === 'intune' && options.length && !templateId) { setError(t(`${P}templateRequired`)); return }
    const own = usesChallenge && challengeMode === 'own'
    const typed = ownChallenge.trim()
    if (own && !typed && !profile?.challenge_set) { setError(t(`${P}challengeRequired`)); return }
    if (usesChallenge && typedHours != null && (!Number.isInteger(typedHours) || typedHours < range[0] || typedHours > range[1])) {
      setError(t(`${P}validityRange`, { min: range[0], max: range[1] })); return
    }
    // Auto-approval is refused without a challenge: a generated one comes first, auto-approval after it
    const deferAuto = usesChallenge && challengeMode === 'generate' && autoApprove && !profile?.challenge_set
    const body = {
      name: n, url_slug: shownSlug, ca_id: Number(ca.id), template_id: templateId ? Number(templateId) : null,
      auto_approve: type === 'intune' ? true : autoApprove && !deferAuto, intune_enabled: type === 'intune',
      intune_app_id: type === 'intune' && appId != null ? Number(appId) : null,
    }
    let saved = profile
    try {
      if (saved) {
        // The profile this setup made: every value again, never `enabled`, the RA only where it is offered
        saved = dataOf(await scepService.updateProfile(saved.id, {
          ...body, ...(raShown ? { ra_enabled: raOnNow } : {}), ...(own && typed ? { challenge_password: typed } : {}),
        }))
      } else {
        saved = dataOf(await scepService.createProfile({ ...body, enabled: true, ra_enabled: raOnNow, ...(own ? { challenge_password: typed } : {}) }))
      }
    } catch (e) {
      // 503: the RA certificate could not be issued, and the profile was not saved
      if (e?.status === 503 && raOnNow) { setRaRefused(true); setError(e.message); return }
      throw e
    }
    keepProfile(saved)
    setProfileId(saved.id)
    setName(saved.name)
    setNameTouched(true)
    setSlug(saved.url_slug)
    setSlugTouched(true)
    setOwnChallenge('')
    tell({ profileId: saved.id })
    let generated = false
    if (usesChallenge && challengeMode === 'generate' && !saved.challenge_set) {
      const res = await scepService.regenerateProfileChallenge(saved.id)
      const value = res?.data?.challenge ?? res?.challenge ?? null
      keepChallenge({ profileId: saved.id, value })
      generated = true
    } else if (own && typed) {
      keepChallenge({ profileId: saved.id, value: typed })
    }
    // Deferred auto-approval, also replayed when an earlier pass generated the challenge but failed to turn it on
    const activate = usesChallenge && autoApprove && !saved.auto_approve && (generated || saved.challenge_set)
    if (activate) await scepService.updateProfile(saved.id, { auto_approve: true })
    if (generated || activate) await reloadProfile(saved)
    if (usesChallenge && typedHours != null) {
      // A global setting: decided on the settings read again now
      let fresh
      try {
        fresh = dataOf(await scepService.getConfig()) || {}
      } catch (e) {
        setError(t(`${P}configReadFailed`, { message: e?.message || '' })); return
      }
      const freshHours = Number(fresh.challenge_validity) || 24
      // The warning stands only for the value it was shown against: another one is shown first, nothing changed
      if (typedHours < freshHours && freshHours !== hours) { setConfig(fresh); setValidityMoved(freshHours); return }
      if (typedHours !== freshHours) await scepService.updateConfig({ challenge_validity: typedHours })
      setConfig({ ...fresh, challenge_validity: typedHours })
      setValidity('')
    }
    goTo(keys.indexOf('values'))
  })

  // ── Values ──
  const valuesProfile = stepKey === 'values' ? profile : null
  const vCa = valuesProfile ? cas.find((c) => c.refid === valuesProfile.ca_refid) || null : null
  const vChain = chainOf(vCa, cas)
  const vRoot = vChain.complete ? vChain.chain[0] : null
  const vTemplate = valuesProfile?.template_id ? templates.find((tpl) => sameId(tpl.id, valuesProfile.template_id)) || null : null
  const vType = valuesProfile ? (valuesProfile.intune_enabled ? 'intune' : sheet ? 'other' : type) : type
  const vPlatforms = PLATFORMS.filter((p) => platforms[p])
  const shownTab = vPlatforms.includes(tab) ? tab : vPlatforms[0]

  // The thumbprints come from each CA's detail; one the operator may not read says so instead
  useEffect(() => {
    if (!vCa) return undefined
    let cancelled = false
    const wanted = [vCa, vRoot].filter((c, i, all) => c && all.findIndex((o) => sameId(o?.id, c.id)) === i)
    for (const c of wanted) {
      casService.getById(c.id)
        .then((res) => { if (!cancelled) setDetails((d) => ({ ...d, [c.id]: dataOf(res) || {} })) })
        .catch(() => { if (!cancelled) setDetails((d) => ({ ...d, [c.id]: { refused: true } })) })
    }
    return () => { cancelled = true }
  }, [vCa?.id, vRoot?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const wantsHttp = !!valuesProfile && vType !== 'intune' && !!config.plain_http
  const canReadSettings = hasPermission('read:settings')
  useEffect(() => {
    if (!wantsHttp || !canReadSettings || httpBase !== null) return undefined
    let cancelled = false
    settingsService.getPublicEndpoints()
      .then((res) => { if (!cancelled) setHttpBase(dataOf(res)?.protocol?.effective_url || '') })
      .catch(() => { if (!cancelled) setHttpBase('') })
    return () => { cancelled = true }
  }, [wantsHttp, canReadSettings]) // eslint-disable-line react-hooks/exhaustive-deps

  const downloadCa = async (c) => {
    try {
      await downloadExport(casService.export(c.id, 'der'), { format: 'cer', name: caLabel(c) || `ca-${c.id}` })
    } catch (e) {
      setError(e?.message || t('messages.errors.loadFailed.generic'))
    }
  }

  const regenerate = async () => {
    const confirmed = await showConfirm(t(`${P}regenerateConfirm`), { title: t('scep.regenerate'), confirmText: t('scep.regenerate'), variant: 'danger' })
    if (!confirmed) return
    run(async () => {
      const res = await scepService.regenerateProfileChallenge(valuesProfile.id)
      keepChallenge({ profileId: valuesProfile.id, value: res?.data?.challenge ?? res?.challenge ?? null })
      await reloadProfile(valuesProfile)
    })
  }

  const stepLabels = keys.map((k) => t(`${P}step_${k}`))

  // ── Bodies ──
  const renderClient = () => (
    <div className="form-fields">
      {/* The step's title already says « Client »: the choice keeps its name for assistive technology only */}
      <ChoiceField name="scep-wizard-type" legend={<span className="sr-only">{t(`${P}typeLegend`)}</span>} value={type} disabled={busy}
        onChange={(v) => { setType(v); setError('') }}
        options={TYPES.map((v) => ({ value: v, label: t(`${P}type_${v}`) }))} />
      {type === 'intune' ? (
        <fieldset className="field full">
          <legend>{t(`${P}platforms`)}</legend>
          {PLATFORMS.map((p) => (
            <label key={p} className="checkbox-line">
              <input type="checkbox" id={`scep-wizard-platform-${p}`} checked={!!platforms[p]} disabled={busy}
                onChange={(e) => setPlatforms((cur) => ({ ...cur, [p]: e.target.checked }))} />
              {t(`${P}platform_${p}`)}
            </label>
          ))}
          <small>{t(`${P}sameProfileBoth`)}</small>
        </fieldset>
      ) : (
        <div className="field full"><Notice role="status">{t(`${P}challengeLifetime`)}</Notice></div>
      )}
      {fips && <div className="field full"><Notice tone="warn" role="status">{t(`${P}fips`)}</Notice></div>}
      {ready && !config.enabled && (
        <div className="field full" data-testid="scep-wizard-scep-off">
          <Notice tone="warn" role="status">{t(`${P}scepOff`)}</Notice>
          <div className="actions">
            <Btn icon="check" write id="scep-wizard-enable" onClick={enableScep} disabled={busy || undefined}>{t(`${P}enableScep`)}</Btn>
          </div>
        </div>
      )}
      {ready && config.enabled && enabledNote && <div className="field full"><Notice tone="success" role="status">{t(`${P}scepEnabled`)}</Notice></div>}
    </div>
  )

  const abandonedBlock = () => abandoned.length > 0 && (
    <div className="field full" data-testid="scep-wizard-abandoned">
      {abandoned.map((a) => (
        <Notice key={a.id} tone="warn" role="status">
          {t(`${P}abandoned`, { name: a.name })}{' '}
          <Btn tone="danger" icon="trash" onClick={() => deleteAbandoned(a)} disabled={busy || undefined}>{t('common.delete')}</Btn>
        </Notice>
      ))}
    </div>
  )

  const appOf = (id) => apps.find((a) => sameId(a.id, id))
  const lastTest = (a) => (a?.last_test_at
    ? t(`${P}appLastTest`, { date: dateTimeOf(a.last_test_at, locale), result: a.last_test_result || '' })
    : t('scep.intuneAppNeverTested'))

  const renderApp = () => {
    const creating = appMode === 'new' || !apps.length
    return (
      <div className="form-fields">
        <div className="field full">
          <Notice role="status">
            {t(`${P}appHelp`)}{' '}
            <a className="text-link" href={GUIDE_STEP_2} target="_blank" rel="noopener noreferrer">{t(`${P}appHelpLink`)}</a>
          </Notice>
        </div>
        {apps.length > 0 && (
          <ChoiceField name="scep-wizard-app-mode" legend={t(`${P}appMode`)} value={appMode} disabled={busy}
            onChange={(v) => { setAppMode(v); setAppVerdict(null); setError('') }}
            options={[{ value: 'existing', label: t(`${P}appExisting`) }, { value: 'new', label: t(`${P}appNew`) }]} />
        )}
        {creating ? (
          <IntuneAppFields formData={appForm} update={(f, v) => setAppForm((cur) => ({ ...cur, [f]: v }))} saved={createdApp}
            secretTarget={appSecretTarget} help={null} idPrefix="scep-wizard-app" autoFocus={false} disabled={busy} />
        ) : (
          <Select id="scep-wizard-app" label={t('scep.intuneApp')} full value={appId == null ? '' : String(appId)}
            onChange={(v) => { setAppId(v ? Number(v) : null); tell({ appId: v ? Number(v) : null }); setAppVerdict(null); setError('') }} hint={lastTest(appOf(appId))}
            options={apps.map((a) => ({ value: String(a.id), label: `${a.name} (${a.tenant_id})` }))} />
        )}
        {twinNote && <div className="field full"><Notice role="status">{twinNote}</Notice></div>}
        {abandonedBlock()}
      </div>
    )
  }

  const renderProfile = () => {
    // A root this operator cannot name has a sentence of its own, never the hidden-CA words as its name
    const rootChoice = root ? t(`${P}rootCertRoot`, { name: caLabel(root) })
      : chain.length && chain[0].parent_id == null ? t(`${P}rootCertRootOutside`) : t(`${P}rootCertRootHidden`)
    return (
      <div className="form-fields">
        <Input id="scep-wizard-name" label={t('common.name')} required value={shownName} maxLength={NAME_MAX} disabled={busy}
          onChange={(e) => { setName(e.target.value); setNameTouched(true) }} />
        <Input id="scep-wizard-slug" label={t('scep.profileSlug')} required value={shownSlug} disabled={busy} mono
          onChange={(e) => { setSlug(e.target.value.toLowerCase()); setSlugTouched(true) }}
          hint={previewForms.map((p) => (
            <span key={p} className="wizard-url">
              {previewForms.length > 1 && <><strong>{t(`${P}platform_${p}`)}</strong> </>}<code>{scepUrl(base, shownSlug || '…', p)}</code>
            </span>
          ))} />
        {listed.length ? (
          <Select id="scep-wizard-ca" label={t('common.certificateAuthority')} full value={caId == null ? '' : String(caId)} disabled={busy}
            placeholder={t('certificates.selectCA')} onChange={(v) => { setCaId(v ? Number(v) : null); setRaRefused(false) }}
            options={listed.map((c) => ({ value: String(c.id), label: c.levelLabel }))}
            hint={unlisted > 0 ? t('cas.notListedForScep', { count: unlisted }) : undefined} />
        ) : (
          <div className="field full" data-testid="scep-wizard-no-ca">
            <Notice tone="warn" role="status">{t(`${P}noCa`)}{' '}<Link className="text-link" to="/cas">{t(`${P}noCaLink`)}</Link></Notice>
          </div>
        )}
        {options.length ? (
          <Select id="scep-wizard-template" label={t('scep.profileTemplate')} full value={templateId} disabled={busy}
            placeholder={t(`${P}templateChoose`)} onChange={(v) => setTemplateChoice(v)} hint={t('scep.profileTemplateHelp')}
            options={[...(type === 'intune' ? [] : [{ value: '', label: t('scep.noTemplate') }]),
              ...options.map((tpl) => ({ value: String(tpl.id), label: tpl.name }))]} />
        ) : <div className="field full"><small>{t(`${P}noTemplates`)}</small></div>}
        {raShown && (
          <ChoiceField name="scep-wizard-ra" legend={t(`${P}rootCertLegend`)} value={raOnNow ? 'root' : 'issuing'} disabled={busy}
            onChange={(v) => { setRaOn(v === 'root'); setRaRefused(false) }}
            options={[
              { value: 'issuing', label: t(`${P}rootCertIssuing`, { name: caLabel(ca) }) },
              { value: 'root', label: rootChoice, disabled: !!ca?.cabf_mode,
                hint: ca?.cabf_mode ? t(`${P}raCabf`, { name: caLabel(ca) }) : undefined },
            ]} />
        )}
        {type === 'intune' && platforms.ios && <div className="field full"><small>{t('scep.raWarning')}</small></div>}
        {usesChallenge && (
          <>
            <ChoiceField name="scep-wizard-challenge" legend={t('scep.challenge')} value={challengeMode} disabled={busy}
              onChange={setChallengeMode}
              options={[{ value: 'generate', label: t(`${P}challengeGenerate`) }, { value: 'own', label: t(`${P}challengeOwn`) }]} />
            {challengeMode === 'own' && (
              <SecretInput id="scep-wizard-challenge-own" label={t(`${P}challengeOwnLabel`)} full value={ownChallenge} disabled={busy}
                onChange={(e) => setOwnChallenge(e.target.value)} required={!profile?.challenge_set}
                placeholder={profile?.challenge_set ? '••••••••' : ''} hint={profile?.challenge_set ? t(`${P}challengeKeep`) : undefined} />
            )}
            <div className="field full">
              <label className="checkbox-line">
                <input type="checkbox" id="scep-wizard-auto" checked={autoApprove} disabled={busy} onChange={(e) => setAutoApprove(e.target.checked)} />
                {t(`${P}autoApprove`)}
              </label>
              <small>{t(autoApprove ? `${P}autoApproveAny` : `${P}manualQueue`)}</small>
            </div>
            <div className="field full">
              <p className="small">{t(`${P}validityNow`, { hours })}</p>
            </div>
            <Input id="scep-wizard-validity" type="number" inputMode="numeric" short min={range[0]} max={range[1]} value={validity} disabled={busy}
              label={t(`${P}validityChange`)} onChange={(e) => { setValidity(e.target.value); setValidityMoved(null) }}
              hint={t(`${P}validityApplies`, { min: range[0], max: range[1] })} />
            {validityMoved != null && (
              <div className="field full"><Notice tone="warn" role="status">{t(`${P}validityMoved`, { hours: validityMoved })}</Notice></div>
            )}
            {typedHours != null && typedHours < hours && (
              <div className="field full"><Notice tone="warn" role="status">{t(`${P}validityLower`, { hours: typedHours })}</Notice></div>
            )}
          </>
        )}
        {type === 'intune' && abandonedBlock()}
      </div>
    )
  }

  // A CA's thumbprint, or where to read it when its detail was refused or the CA is not in the list
  const thumb = (c, kind) => {
    const label = kind === 'sha1' ? t(`${P}sha1`) : t(`${P}sha256`)
    if (!c) return { label, absent: missingCa(vChain.chain) }
    const d = details[c.id]
    const value = d?.[kind === 'sha1' ? 'thumbprint_sha1' : 'thumbprint_sha256']
    if (value) return copyRow(label, value, 'hex')
    return { label, absent: d?.refused ? t(`${P}seeCasPage`) : '…' }
  }

  const tplValues = templateValues(vTemplate)
  const templateRows = (fields) => tplValues && [
    tplValues.keyUsage.length > 0 && [fields.keyUsage, tplValues.keyUsage.join(', ')],
    tplValues.eku.length > 0 && [fields.eku, tplValues.eku.join(', ')],
    tplValues.validityDays && { label: fields.validity, value: t(`${P}days`, { days: tplValues.validityDays }), sub: t(`${P}validityNote`) },
  ]

  const trusted = (platform) => (
    <div className="field full" data-testid={`scep-wizard-trusted-${platform}`}>
      <span>{t(`${P}trustedTitle`)}</span>
      <ul className="record-list">
        {trustedCertificates({ platform, chain: vChain.chain, complete: vChain.complete }).map((e, i) => (
          <li key={e.ca?.id ?? `outside-${i}`}>
            <div className="rl-main">
              <strong>{e.ca ? caLabel(e.ca) : missingCa(vChain.chain)}</strong>
              <span className="rl-meta">{e.store ? t(`${P}store`, { store: e.store }) : t(`${P}role_${e.role}`)}</span>
            </div>
            {e.ca && (
              <div className="rl-action">
                <Btn icon="download" aria-label={t(`${P}downloadCa`, { name: caLabel(e.ca) })} onClick={() => downloadCa(e.ca)}>{t(`${P}download`)}</Btn>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  )

  const intunePanel = (platform) => {
    const ra = !!valuesProfile.ra_enabled
    const rc = rootCertificate({ platform, raEnabled: ra, issuing: vCa, root: vRoot, details })
    const url = scepUrl(base, valuesProfile.url_slug, platform)
    return (
      <>
        {platform === 'ios' && ra && <div className="field full"><Notice tone="warn" role="status">{t('scep.raWarning')}</Notice></div>}
        <div className="field full">
          <span>{INTUNE_FIELDS.scepUrls}</span>
          <CommandBlock text={url} label={INTUNE_FIELDS.scepUrls} wrap testId={`scep-wizard-url-${platform}`} />
          {platform === 'windows' && <small>{t(`${P}windowsUrl`)}</small>}
        </div>
        <div className="field full">
          <Facts items={[
            { label: INTUNE_FIELDS.rootCertificate, value: rc.ca ? caLabel(rc.ca) : missingCa(vChain.chain),
              sub: t(rc.role === 'root' ? `${P}rootCertIsRoot` : `${P}rootCertIsIssuing`) },
            thumb(rc.ca, 'sha1'),
            [INTUNE_FIELDS.certificateType, INTUNE_VALUES.certificateType],
            copyRow(INTUNE_FIELDS.subjectName, INTUNE_VALUES.subjectName),
            { label: INTUNE_FIELDS.san, value: <>{INTUNE_VALUES.sanType} = <span className="mono">{INTUNE_VALUES.sanValue}</span></> },
            ...(templateRows(INTUNE_FIELDS) || []),
            [INTUNE_FIELDS.keySize, INTUNE_VALUES.keySize],
            [INTUNE_FIELDS.hash, INTUNE_VALUES.hash],
            [INTUNE_FIELDS.renewal, INTUNE_VALUES.renewal],
          ]} data-testid={`scep-wizard-facts-${platform}`} />
        </div>
        {trusted(platform)}
      </>
    )
  }

  const tabId = (p) => `scep-wizard-tab-${p}`
  const onTabKey = (e) => {
    const i = vPlatforms.indexOf(shownTab)
    const n = vPlatforms.length
    const to = { ArrowRight: (i + 1) % n, ArrowLeft: (i - 1 + n) % n, Home: 0, End: n - 1 }[e.key]
    if (to === undefined) return
    e.preventDefault()
    setTab(vPlatforms[to])
    document.getElementById(tabId(vPlatforms[to]))?.focus()
  }

  const renderIntuneValues = () => (
    <>
      {vPlatforms.length > 1 && (
        <div className="segmented" role="tablist" aria-label={t(`${P}platforms`)}>
          {vPlatforms.map((p) => (
            <button key={p} type="button" role="tab" id={tabId(p)} aria-selected={shownTab === p} aria-controls="scep-wizard-tabpanel"
              tabIndex={shownTab === p ? 0 : -1} onClick={() => setTab(p)} onKeyDown={onTabKey}>{t(`${P}platform_${p}`)}</button>
          ))}
        </div>
      )}
      <div className="form-fields" id="scep-wizard-tabpanel" role={vPlatforms.length > 1 ? 'tabpanel' : undefined}
        aria-labelledby={vPlatforms.length > 1 ? tabId(shownTab) : undefined}>
        {intunePanel(shownTab)}
      </div>
    </>
  )

  const renderOtherValues = () => {
    const url = scepUrl(base, valuesProfile.url_slug, 'device')
    const http = wantsHttp ? httpScepUrl(httpBase, valuesProfile.url_slug) : null
    const held = challenge && sameId(challenge.profileId, valuesProfile.id) ? challenge.value : null
    const ends = challengeExpiresAt(valuesProfile.challenge_generated_at, hours)
    const device = vType === 'device' || vType === 'other'
    return (
      <div className="form-fields">
        <div className="field full">
          <span>{t('scep.enrollmentUrl')}</span>
          <CommandBlock text={url} label={t('scep.enrollmentUrl')} wrap testId="scep-wizard-url-device" />
        </div>
        {wantsHttp && (
          <div className="field full" data-testid="scep-wizard-http">
            <span>{t(`${P}httpUrl`)}</span>
            {http ? <CommandBlock text={http} label={t(`${P}httpUrl`)} wrap testId="scep-wizard-url-http" /> : <small>{t(`${P}httpSeeSettings`)}</small>}
          </div>
        )}
        <div className="field full" data-testid="scep-wizard-challenge">
          <span>{t('scep.challenge')}</span>
          {held ? <CommandBlock text={held} label={t('scep.challenge')} wrap testId="scep-wizard-challenge-value" /> : (
            <small>{t(valuesProfile.challenge_set ? 'scep.challengeHidden' : 'scep.challengeNone')}</small>
          )}
          {!held && (
            <div className="actions">
              <Btn icon="refresh" write id="scep-wizard-regenerate" onClick={regenerate} disabled={busy || undefined}>{t('scep.regenerate')}</Btn>
            </div>
          )}
          {ends && <small>{t(`${P}challengeEnds`, { date: dateTimeOf(ends.toISOString(), locale) })}</small>}
          <small>{t(`${P}challengeLifetime`)}</small>
        </div>
        <div className="field full">
          <Facts items={[
            [t(`${P}caToDeclare`), vCa ? caLabel(vCa) : missingCa(vChain.chain)],
            vCa && thumb(vCa, 'sha1'),
            vCa && thumb(vCa, 'sha256'),
            ...(templateRows({ keyUsage: t(`${P}keyUsage`), eku: t(`${P}eku`), validity: t(`${P}validity`) }) || []),
            [t(`${P}keySize`), t(`${P}keySizeRsa`)],
          ]} data-testid="scep-wizard-facts-device" />
        </div>
        {trusted('device')}
        {device && (
          <div className="field full">
            <span>{t('scep.ciscoExample')}</span>
            <CommandBlock text={ciscoSnippet(http || url)} label={t('scep.ciscoExample')} testId="scep-wizard-cisco" />
            {!config.plain_http && (
              <Notice role="status">
                {t(`${P}plainHttpOff`)}{' '}
                {onOpenConfig && <button type="button" className="text-link" onClick={onOpenConfig}>{t(`${P}plainHttpLink`)}</button>}
              </Notice>
            )}
          </div>
        )}
      </div>
    )
  }

  const renderValues = () => {
    if (!valuesProfile) return ready ? <Notice tone="warn" role="status">{t(`${P}profileGone`)}</Notice> : null
    return (
      <div className="form-fields">
        <Input id="scep-wizard-base" label={t(`${P}publicBase`)} full value={base} onChange={(e) => setBase(e.target.value)}
          hint={t(`${P}publicBaseHint`)} aria-describedby={isLocalAddress(base) ? 'scep-wizard-local' : undefined} />
        {isLocalAddress(base) && <div className="field full"><Notice tone="warn" role="status" id="scep-wizard-local">{t(`${P}localAddress`)}</Notice></div>}
        <div className="field full">
          {vType === 'intune' ? renderIntuneValues() : renderOtherValues()}
        </div>
        {sheet && onEditProfile && (
          <div className="field full">
            <div className="actions"><Btn icon="edit" onClick={() => onEditProfile(valuesProfile)}>{t(`${P}editProfile`)}</Btn></div>
          </div>
        )}
      </div>
    )
  }

  const loading = !loaded
  const problem = loaded?.error != null ? (
    <>
      <Notice tone="bad" role="alert">{t(`${P}loadFailed`, { message: loaded.error })}</Notice>
      <div className="actions"><Btn icon="refresh" onClick={load}>{t(`${P}retry`)}</Btn></div>
    </>
  ) : stepKey === 'app' && appVerdict ? (
    <TestVerdict message={appVerdict.message} busy={busy} onFix={() => setAppVerdict(null)} onContinue={() => passApp(appVerdict.id, twinNote ? [twinNote] : [])} />
  ) : stepKey === 'profile' && raRefused ? (
    <>
      <Notice tone="warn" role="status">{t(profile ? `${P}raRefusedKept` : `${P}raRefused`)}</Notice>
      <div className="actions"><Btn icon="left" onClick={() => { setRaOn(false); setRaRefused(false); setError('') }}>{t(`${P}raWithout`)}</Btn></div>
    </>
  ) : null

  const bodies = { client: renderClient, app: renderApp, profile: renderProfile, values: renderValues }
  const nexts = { client: nextClient, app: nextApp, profile: nextProfile }
  const nextAct = {
    app: appMode !== 'new' && apps.length ? 'test' : createdApp ? 'saveTest' : 'createTest',
    profile: profile ? 'saveProfile' : 'createProfile',
  }[stepKey]
  const noCa = stepKey === 'profile' && !listed.length
  const intro = stepKey === 'values' ? t(`${P}intro_values_${vType === 'intune' ? 'intune' : 'other'}`) : t(`${P}intro_${stepKey}`)

  return (
    <WizardDialog title={t(`${P}title`)} testId="scep-wizard" steps={stepLabels} step={Math.min(step, keys.length - 1)} progressLabel={t(`${P}progress`)}
      busy={busy} onGo={sheet ? undefined : (i) => goTo(i)} onClose={close} titleId="scep-wizard-step-title" intro={intro}
      carried={carried.length > 0 && carried.map((n) => <span key={n} style={{ display: 'block' }}>{n}</span>)} carriedTone="info"
      error={error} errorId="scep-wizard-error" problem={problem} problemKeys={[appVerdict, raRefused, loaded?.error]}
      problemTestId="scep-wizard-problem" onPrevious={() => goTo(step - 1)} onNext={nexts[stepKey]} nextAct={nextAct} nextId="scep-wizard-next"
      nextDisabled={loading || !ready || noCa} onFinish={() => onFinish?.(valuesProfile?.id ?? profileId)} finishId="scep-wizard-finish">
      {loading ? <p className="small muted">{t('common.loading')}</p> : bodies[stepKey]()}
    </WizardDialog>
  )
}
