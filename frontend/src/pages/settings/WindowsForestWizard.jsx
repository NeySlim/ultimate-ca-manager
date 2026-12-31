/**
 * One Active Directory forest set up for Windows enrollment in five steps: the shared settings, an AD
 * connector, the realm's profile, its keytab (with the domain controller commands), then the stations.
 * Each Suivant saves through the routes the other screens use; closing keeps what is saved, and a
 * reopening resumes from `resume` (held by the section) or, after a reload, from what exists.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { WizardDialog, useWizardRun } from '../../components/atelier/WizardDialog'
import { TestVerdict } from '../../components/atelier/TestVerdict'
import { CommandBlock } from '../../components/atelier/CommandBlock'
import { TextLines } from '../../components/atelier/TextLines'
import { Btn } from '../../components/atelier/Btn'
import { Pill } from '../../components/atelier/Pill'
import { RecordList, RecordRow } from '../../components/atelier/Detail'
import { ChoiceField, Input, Notice, Select } from '../../components/atelier/Form'
import { FieldError } from '../../components/atelier/SettingsView'
import { adConnectorsService, templatesService, windowsProfilesService } from '../../services'
import { isConnectionTestFailure } from '../../services/connectionTest'
import { noticesOf } from '../../lib/notices'
import { pickerCas, unlistedPickerCas, withLevels } from '../../lib/caSelection'
import { realmOfBaseDn } from '../../lib/windowsProfile'
import { secretRequiredForTarget } from '../../lib/secretTarget'
import { useFipsMode } from '../../lib/policyAlgorithms'
import { AdConnectorFields } from './AdConnectorForm'
import { useAdConnectorDraft } from './useAdConnectorDraft'
import { KeytabEntries } from './WindowsProfileEditor'
import {
  accountNameProblem, defaultServiceHost, forestReadiness, kerberosPolicyUrl, parseSpn, sameSpn,
  serviceHostProblem, spnOf, uniqueProfileName,
} from './windowsForest'
import { ktpassCommands, ktutilCommands, kvnoProblem, realmProblem, saltProblem, stationCommands } from './windowsForestCommands'

const P = 'xcepWstep.forestWizard.'
// Each command with its sentence stands apart from the next one
const BLOCKS_STYLE = { display: 'grid', gap: 18 }
const LAST = 4
const KEYTAB_MAX = 256 * 1024
const AES256 = 18
const PROFILE_PAGE = 200
const AUDIT_REFUSALS = '/audit?search=windows_enrollment.refused'
const CONNECTOR_DEFAULTS = { defaults: { port: 636, use_ssl: true, enabled: true }, prefillName: true }

// The names Windows shows, kept in English in every language and drawn as code inside the sentences
const GPO_NAMES = {
  gpmc: 'Group Policy Management',
  computer: 'Computer Configuration > Policies > Windows Settings > Security Settings > Public Key Policies',
  user: 'User Configuration',
  enrollPolicy: 'Certificate Services Client - Certificate Enrollment Policy',
  autoEnroll: 'Certificate Services Client - Auto-Enrollment',
  model: 'Configuration Model',
  enabled: 'Enabled',
  auth: 'Windows integrated',
  validate: 'Validate Server',
  autoFlag: 'Enable for automatic enrollment and renewal',
  adPolicy: 'Active Directory Enrollment Policy',
  renew: 'Renew expired certificates, update pending certificates, and remove revoked certificates',
  update: 'Update certificates that use certificate templates',
  roots: 'Trusted Root Certification Authorities',
}
const MARK = '\u0001'

/** The sentence *key* with each `{{name}}` of GPO_NAMES drawn as code. */
function withNames(t, key) {
  const marks = Object.fromEntries(Object.keys(GPO_NAMES).map((k) => [k, `${MARK}${k}${MARK}`]))
  return t(key, marks).split(MARK)
    .map((part, i) => (i % 2 ? <code key={i}>{GPO_NAMES[part] ?? part}</code> : part))
}

const dataOf = (res) => res?.data ?? res
const sameId = (a, b) => a != null && b != null && Number(a) === Number(b)
const realmOf = (c) => (c ? c.realm || realmOfBaseDn(c.base_dn) : null)
const sameSet = (a, b) => a.length === b.length && a.every((x) => b.includes(x))

export default function WindowsForestWizard({ cas = [], hasPermission, resume = {}, onResume, onClose }) {
  const { t } = useTranslation()
  const fips = useFipsMode()
  const can = (p) => Boolean(hasPermission?.(p))
  const canWstep = can('write:wstep')
  const canReadConnectors = can('read:ad_connector')
  const canWriteConnectors = can('write:ad_connector')

  const [step, setStep] = useState(() => {
    let s = Math.min(Math.max(Number(resume.step) || 0, 0), LAST)
    if (s >= 2 && resume.connectorId == null) s = 1
    if (s >= 3 && resume.profileId == null) s = 2
    return s
  })
  const { busy, error, setError, run, requestClose } = useWizardRun()
  const [carried, setCarried] = useState({ tone: 'info', lines: [] })

  // What the server holds, read again before each decision
  const [settings, setSettings] = useState(null)
  const [connectors, setConnectors] = useState([])
  const [templates, setTemplates] = useState([])
  const [templatesUnreadable, setTemplatesUnreadable] = useState(false)
  const [defaultDetail, setDefaultDetail] = useState(null)
  const [profile, setProfile] = useState(null)

  // Step 1
  const [xcepOn, setXcepOn] = useState(true)
  const [wstepOn, setWstepOn] = useState(false)
  const [kerberosOn, setKerberosOn] = useState(true)
  const [host, setHost] = useState('')
  const hostSeeded = useRef(false)

  // Step 2
  const [connectorId, setConnectorId] = useState(resume.connectorId ?? null)
  const [connMode, setConnMode] = useState('existing')
  const [createdConnector, setCreatedConnector] = useState(null)
  const draft = useAdConnectorDraft(createdConnector, CONNECTOR_DEFAULTS)
  const [connVerdict, setConnVerdict] = useState(null)

  // Step 3
  const [profileId, setProfileId] = useState(resume.profileId ?? null)
  const [form, setForm] = useState({ name: '', ca: '', templateIds: [], group: '', isDefault: false })

  // Step 4
  const [tool, setTool] = useState(resume.tool || 'ktpass')
  const [account, setAccount] = useState(resume.account || 'svc-ucm')
  const [kvno, setKvno] = useState('')
  const [salt, setSalt] = useState('')
  const [keytabFile, setKeytabFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [keytabError, setKeytabError] = useState('')

  // Step 5
  const [policyUrl, setPolicyUrl] = useState('')

  // ── Reads ──
  const loadSettings = async () => {
    const s = dataOf(await windowsProfilesService.getSettings())
    setSettings(s)
    if (!hostSeeded.current) {
      hostSeeded.current = true
      setHost(resume.host || defaultServiceHost(s.kerberos_spn, window.location.hostname))
    }
    return s
  }
  const loadConnectors = async () => {
    if (!canReadConnectors) return []
    const list = dataOf(await adConnectorsService.list()) || []
    setConnectors(list)
    return list
  }
  const loadProfiles = async () => {
    return dataOf(await windowsProfilesService.list({ per_page: PROFILE_PAGE })) || []
  }
  const loadProfile = async (id) => {
    if (id == null) { setProfile(null); return null }
    const p = dataOf(await windowsProfilesService.get(id))
    setProfile(p)
    return p
  }
  // Templates refused to the user's rights (403) leave the step open, with none to choose; another failure is shown
  const loadTemplates = async () => {
    let unreadable = false
    const list = dataOf(await templatesService.getAll().catch((e) => {
      if (e?.status !== 403) throw e
      unreadable = true
      return { data: [] }
    })) || []
    setTemplates(list)
    setTemplatesUnreadable(unreadable)
    return list
  }

  // The data a step decides on, read when it is entered
  const prepare = async (i, ids = {}) => {
    const pid = 'profileId' in ids ? ids.profileId : profileId
    if (i === 0) await loadSettings()
    if (i === 1) {
      const s = settings || await loadSettings()
      const [list, profs] = await Promise.all([loadConnectors(), loadProfiles()])
      setDefaultDetail(s.default_profile ? dataOf(await windowsProfilesService.get(s.default_profile.id)) : null)
      if (createdConnector) return
      const kept = list.find((c) => sameId(c.id, connectorId))
      const served = new Set(profs.map((p) => p.realm).filter(Boolean))
      const pick = kept || list.find((c) => !served.has(realmOf(c))) || list[0]
      setConnectorId(pick?.id ?? null)
      setConnMode(list.length ? 'existing' : 'new')
    }
    if (i === 2) {
      const [read, profs, p] = await Promise.all([connectors.length ? null : loadConnectors(), loadProfiles(), loadProfile(pid), loadTemplates()])
      // The connector from what was just read: the state still holds the list of before
      const realm = realmOf(ids.connector || (read ? read.find((c) => sameId(c.id, connectorId)) : connectorOf()))
      setForm(p ? {
        name: p.name, ca: p.issuing_ca_refid || '', templateIds: p.template_ids || [],
        group: p.allowed_ad_group || '', isDefault: false,
      } : {
        name: uniqueProfileName(realm || '', profs.map((x) => x.name)), ca: '', templateIds: [], group: '', isDefault: false,
      })
    }
    if (i === 3) {
      await loadProfile(pid)
      setKeytabFile(null); setPreview(null); setKeytabError('')
    }
    if (i === LAST) {
      const [s] = await Promise.all([loadSettings(), loadProfile(pid), loadConnectors(), templates.length ? null : loadTemplates()])
      const parsed = parseSpn(s.kerberos_spn)
      setPolicyUrl((url) => url || (parsed ? kerberosPolicyUrl(parsed.host, window.location.port) : ''))
    }
  }

  // The first read: the settings, then what the step resumed at needs
  useEffect(() => {
    run(async () => {
      await loadSettings()
      await prepare(step)
    })
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const goTo = (next, notes = []) => {
    setError('')
    setConnVerdict(null)
    const tone = notes.some((n) => n.tone === 'warn') ? 'warn' : notes.some((n) => n.tone === 'success') ? 'success' : 'info'
    setCarried({ tone, lines: notes.map((n) => n.text).filter(Boolean) })
    setStep(next)
    onResume?.({ step: next })
  }
  const go = (i) => run(async () => { await prepare(i); goTo(i) })
  const close = () => requestClose(onClose)

  // ── Step 1: shared settings ──
  const hasWstep = Boolean(settings && 'wstep_enabled' in settings)
  const libraryMissing = settings?.library_available === false
  const savedSpn = parseSpn(settings?.kerberos_spn)
  const spnLocked = Boolean(settings?.kerberos_spn && settings?.keytab_set)
  const spnService = savedSpn?.service || 'HTTP'
  // WSTEP is the operator's to tick: without write:wstep the box is held and the step passes without it
  const wstepLocked = hasWstep && !settings.wstep_enabled && !canWstep
  const hostProblem = spnLocked ? null : serviceHostProblem(host)

  const nextSettings = () => run(async () => {
    const s = await loadSettings()
    if (s.library_available === false) { setError(t(`${P}libraryMissing`)); return }
    const readable = 'wstep_enabled' in s
    const locked = Boolean(s.kerberos_spn && s.keytab_set)
    const service = parseSpn(s.kerberos_spn)?.service || 'HTTP'
    const patch = {}
    if (!s.xcep_enabled && xcepOn) patch.xcep_enabled = true
    if (readable && !s.wstep_enabled && wstepOn && canWstep) patch.wstep_enabled = true
    if (!s.kerberos_enabled && kerberosOn) patch.kerberos_enabled = true
    if (!locked) {
      const problem = serviceHostProblem(host)
      if (problem) { setError(t(`${P}hostProblem.${problem}`)); return }
      if (!sameSpn(s.kerberos_spn, host, service)) patch.kerberos_spn = spnOf(host, service)
    }
    const notes = []
    if (Object.keys(patch).length) {
      const res = await windowsProfilesService.updateSettings(patch)
      const reload = res?.data?.listener_reload
      if (reload === 'failed') notes.push({ tone: 'warn', text: res.message })
      else if (reload && res.message) notes.push({ tone: 'info', text: res.message })
      await loadSettings()
    }
    if (!spnLocked) onResume?.({ host })
    await prepare(1)
    goTo(1, notes)
  })

  const switchRow = (id, key, title, on, setOn, extra) => {
    const served = Boolean(settings?.[key])
    return (
      <div className="field full" key={id}>
        <label className="checkbox-line">
          <input type="checkbox" id={id} checked={served || on} disabled={served || busy || (key === 'wstep_enabled' && !canWstep) || undefined}
            onChange={(e) => setOn(e.target.checked)} />
          {t(title)}
          {served && <> <Pill tone="good" label={t(`${P}alreadyOn`)} /></>}
        </label>
        {extra}
      </div>
    )
  }

  const renderSettings = () => {
    // A first read that failed: its refusal heads the step, and the read is offered again
    if (!settings) {
      return error ? <div className="actions"><Btn icon="refresh" onClick={() => run(loadSettings)} disabled={busy || undefined}>{t(`${P}checkAgain`)}</Btn></div> : null
    }
    return (
      <div className="form-fields">
        {libraryMissing && (
          <div className="field full">
            <Notice tone="warn">
              <strong>{t('xcepWstep.kerberosLibraryWarningTitle')}</strong>{' '}{t('xcepWstep.kerberosLibraryWarningDesc')}{' '}{t('xcepWstep.kerberosLibraryWarningFix')}
              <span className="command-line"><code>apt-get install libkrb5-dev build-essential python3-dev && pip install pyspnego[kerberos]</code></span>
            </Notice>
            <div className="actions"><Btn icon="refresh" id="forest-wizard-recheck" onClick={() => run(loadSettings)} disabled={busy || undefined}>{t(`${P}checkAgain`)}</Btn></div>
          </div>
        )}
        <fieldset className="field full">
          <legend className="sr-only">{t(`${P}services`)}</legend>
          {switchRow('forest-wizard-xcep', 'xcep_enabled', 'xcepWstep.xcepTitle', xcepOn, setXcepOn)}
          {hasWstep
            ? switchRow('forest-wizard-wstep', 'wstep_enabled', 'xcepWstep.wstepTitle', wstepOn, setWstepOn,
              !settings.wstep_enabled && <small>{t(`${P}wstepTls`)}</small>)
            : <p className="small muted" data-testid="forest-wizard-wstep-unreadable">{t(`${P}wstepUnreadable`)}</p>}
          {wstepLocked && <Notice role="status">{t(`${P}wstepPermission`)}</Notice>}
          {switchRow('forest-wizard-kerberos', 'kerberos_enabled', 'xcepWstep.kerberosTitle', kerberosOn, setKerberosOn)}
        </fieldset>
        <Input id="forest-wizard-host" full label={t(`${P}serviceHost`)} value={spnLocked ? (savedSpn?.host ?? '') : host} readOnly={spnLocked || undefined} disabled={busy}
          onChange={(e) => setHost(e.target.value)} placeholder="ucm.example.com" spellCheck={false} autoComplete="off"
          hint={spnLocked ? t(`${P}hostShared`) : t(`${P}hostHint`, { spn: spnOf(host || 'ucm.example.com', spnService) })}
          error={host && hostProblem ? t(`${P}hostProblem.${hostProblem}`) : undefined} />
        {spnLocked && (
          <p className="field full small"><Link className="text-link" to="/windows">{t(`${P}hostSharedLink`)}</Link></p>
        )}
        {savedSpn && savedSpn.service !== 'HTTP' && (
          <div className="field full"><Notice tone="warn" role="status">{t(`${P}spnNotHttp`, { spn: settings.kerberos_spn })}</Notice></div>
        )}
        <div className="field full">
          <p className="small">{t(`${P}hostHttps`)}</p>
          <p className="small">{t(`${P}hostAlias`)}</p>
          <p className="small">{t(`${P}hostNotComputer`)}</p>
          <p className="small">{t(`${P}hostTrust`)}</p>
        </div>
      </div>
    )
  }

  // ── Step 2: AD connector ──
  const connectorOf = (c) => c || (connMode === 'new' ? createdConnector : connectors.find((x) => sameId(x.id, connectorId))) || null
  const creating = connMode === 'new'
  const connRealm = creating ? (createdConnector ? realmOf(createdConnector) : realmOfBaseDn(draft.formData.base_dn)) : realmOf(connectorOf())
  const choosable = connectors.length > 0 || canWriteConnectors
  const defaultTakesConnector = creating && !createdConnector && defaultDetail && !defaultDetail.connector_id

  const keepConnector = (saved) => setConnectors((list) => (list.some((c) => sameId(c.id, saved.id))
    ? list.map((c) => (sameId(c.id, saved.id) ? { ...c, ...saved } : c)) : [...list, saved]))

  // The connector is chosen: the realm's profile is looked up afresh, exactly, and resumed if it exists
  const finishConnector = async (c, notes) => {
    const realm = realmOf(c)
    if (!realm) { setError(t(`${P}connectorNoRealm`)); return }
    const found = (dataOf(await windowsProfilesService.list({ q: realm, per_page: PROFILE_PAGE })) || []).find((p) => p.realm === realm)
    const pid = found?.id ?? null
    setConnectorId(c.id)
    setProfileId(pid)
    onResume?.({ connectorId: c.id, profileId: pid })
    await prepare(2, { profileId: pid, connector: c })
    goTo(2, notes)
  }

  // The saved test records verdict, health and SID on the row; its failure is said and the step passes
  const savedTest = async (c, notes) => {
    try {
      const res = await adConnectorsService.testSaved(c.id)
      if (dataOf(res)?.partial) notes.push({ tone: 'warn', text: dataOf(res).message || t(`${P}connectorPartial`) })
    } catch (e) {
      if (!isConnectionTestFailure(e)) throw e
      notes.push({ tone: 'warn', text: t(`${P}savedTestFailed`, { message: e.message }) })
    }
    const fresh = (await loadConnectors()).find((x) => sameId(x.id, c.id))
    return fresh || c
  }

  // Once stored, the secret is the server's: a later change of target asks for it again
  const keepSaved = (saved) => {
    setCreatedConnector(saved)
    draft.updateField('bind_password', '')
  }

  const createConnector = async (body, notes) => {
    const saved = dataOf(await adConnectorsService.create(body))
    keepSaved(saved)
    keepConnector(saved)
    setConnectorId(saved.id)
    onResume?.({ connectorId: saved.id })
    const tested = await savedTest(saved, notes)
    await finishConnector(tested, notes)
  }

  const connectorBodyProblem = (body) => {
    if (!body.name) return t(`${P}connectorNameRequired`)
    if (!body.servers.length) return t(`${P}connectorServersRequired`)
    if (!realmOfBaseDn(body.base_dn)) return t(`${P}connectorBaseDn`)
    if (body.enabled && (!body.bind_dn.trim() || (!body.bind_password && !createdConnector))) return t(`${P}connectorBindRequired`)
    return null
  }

  const nextConnector = () => run(async () => {
    setConnVerdict(null)
    const notes = []
    if (creating) {
      const body = draft.payload()
      const problem = connectorBodyProblem(body)
      if (problem) { setError(problem); return }
      if (createdConnector) {
        // Corriger after the creation: the same connector, every value again, its secret with a new target
        if (secretRequiredForTarget(draft.secretTarget)) { setError(t('common.secretRequiredForTarget')); return }
        if (!body.bind_password) delete body.bind_password
        const saved = dataOf(await adConnectorsService.update(createdConnector.id, body))
        keepSaved(saved)
        keepConnector(saved)
        try {
          await adConnectorsService.testSaved(saved.id)
        } catch (e) {
          if (!isConnectionTestFailure(e)) throw e
          draft.setTestResults(e.data?.details?.servers || null)
          setConnVerdict({ kind: 'saved', message: e.message, connector: saved })
          return
        }
        await finishConnector(saved, notes)
        return
      }
      // Tested before it is created: a connector that cannot bind is not left behind unless asked
      try {
        const res = await adConnectorsService.test(body)
        draft.setTestResults(dataOf(res)?.servers || null)
        if (dataOf(res)?.partial) notes.push({ tone: 'warn', text: dataOf(res).message || t(`${P}connectorPartial`) })
      } catch (e) {
        if (!isConnectionTestFailure(e)) throw e
        draft.setTestResults(e.data?.details?.servers || null)
        setConnVerdict({ kind: 'values', message: e.message, body })
        return
      }
      await createConnector(body, notes)
      return
    }
    const c = connectorOf()
    if (!c) { setError(t(`${P}connectorChoose`)); return }
    if (canWriteConnectors) {
      try {
        const res = await adConnectorsService.testSaved(c.id)
        if (dataOf(res)?.partial) notes.push({ tone: 'warn', text: dataOf(res).message || t(`${P}connectorPartial`) })
      } catch (e) {
        if (!isConnectionTestFailure(e)) throw e
        setConnVerdict({ kind: 'existing', message: e.message, connector: c })
        return
      }
    }
    await finishConnector(c, notes)
  })

  const forceConnector = () => run(async () => {
    const v = connVerdict
    setConnVerdict(null)
    if (v.kind === 'values') await createConnector(v.body, [])
    else await finishConnector(v.connector, [])
  })

  const HEALTH_KEYS = { up: 'adConnector.healthStateUp', degraded: 'adConnector.healthStateDegraded', down: 'adConnector.healthStateDown' }
  const healthLabel = (state) => t(HEALTH_KEYS[state] || `${P}healthUnknown`)

  const renderConnector = () => (
    <div className="form-fields">
      {!canReadConnectors && <p className="field full small">{t(`${P}connectorNoRead`)}</p>}
      {!canWriteConnectors && <p className="field full small">{t(`${P}connectorAdminOnly`)}</p>}
      {connectors.length > 0 && canWriteConnectors && (
        <ChoiceField name="forest-wizard-conn-mode" legend={<span className="sr-only">{t(`${P}connectorMode`)}</span>} value={connMode}
          onChange={(v) => { setConnMode(v); setConnVerdict(null); setError('') }} disabled={busy}
          options={[{ value: 'existing', label: t(`${P}connectorExisting`) }, { value: 'new', label: t(`${P}connectorNew`) }]} />
      )}
      {!creating ? (
        connectors.length > 0 && (
          <>
            <Select id="forest-wizard-connector" full label={t('xcepWstep.connector')} value={connectorId == null ? '' : String(connectorId)}
              onChange={(v) => { setConnectorId(v ? Number(v) : null); setConnVerdict(null) }}
              options={connectors.map((c) => ({ value: String(c.id), label: realmOf(c) ? `${c.name} (${realmOf(c)})` : c.name }))} />
            {!canWriteConnectors && connectorOf() && (
              <p className="field full small" data-testid="forest-wizard-connector-health">
                {t(`${P}connectorHealth`, { state: healthLabel(connectorOf().health?.state), result: connectorOf().last_test_result || '-' })}
              </p>
            )}
          </>
        )
      ) : (
        <>
          <p className="field full small">{t(`${P}ldapsCertificate`)}</p>
          <AdConnectorFields draft={draft} idPrefix="forest-ad" autoFocus={false} />
        </>
      )}
      {!choosable && <p className="field full small">{t(`${P}connectorNone`)}</p>}
      <div className="field full">
        <span>{t('xcepWstep.realm')}</span>
        <span className="mono" data-testid="forest-wizard-realm">{connRealm || '-'}</span>
        <small>{t(`${P}realmFromConnector`)}</small>
      </div>
      {defaultTakesConnector && (
        <div className="field full" data-testid="forest-wizard-default-notice">
          <Notice role="status">
            {t(`${P}defaultGetsConnector`, { name: defaultDetail.name })}
            {defaultDetail.realm && connRealm && defaultDetail.realm !== connRealm && <>{' '}{t(`${P}defaultRealmDiffers`, { realm: defaultDetail.realm })}</>}
            {!defaultDetail.realm && connRealm && <>{' '}{t(`${P}defaultTakesRealm`, { realm: connRealm })}</>}
          </Notice>
        </div>
      )}
    </div>
  )

  // ── Step 3: profile ──
  const offerDefault = settings?.default_profile === null && !profile?.is_default
  const caOptions = withLevels(t, cas, pickerCas(cas, form.ca), (ca) => ca.descr || ca.common_name).map((ca) => ({ value: ca.refid, label: ca.levelLabel }))
  const unlisted = unlistedPickerCas(cas, form.ca)
  const activeTemplates = templates.filter((tpl) => tpl.is_active !== false)
  const autoenrollTemplates = activeTemplates.filter((tpl) => tpl.autoenroll_enabled)
  const setField = (k) => (v) => setForm((f) => ({ ...f, [k]: v }))

  const nextProfile = () => run(async () => {
    const c = connectorOf()
    const realm = realmOf(c)
    const name = form.name.trim()
    if (!name) { setError(t(`${P}profileNameRequired`)); return }
    if (!form.ca) { setError(t(`${P}profileCaRequired`)); return }
    const group = form.group.trim() || null
    let res
    if (!profile) {
      res = await windowsProfilesService.create({
        name, realm, connector_id: c?.id ?? null, issuing_ca_refid: form.ca, template_ids: form.templateIds, allowed_ad_group: group,
        ...(offerDefault && form.isDefault ? { is_default: true } : {}),
      })
    } else {
      // Only what changed: realm and connector are checked together whenever either is sent
      const body = {}
      if (name !== profile.name) body.name = name
      if ((profile.realm || null) !== realm) body.realm = realm
      if (!sameId(profile.connector_id, c?.id)) body.connector_id = c?.id ?? null
      if (form.ca !== (profile.issuing_ca_refid || '')) body.issuing_ca_refid = form.ca
      if (!sameSet(form.templateIds, profile.template_ids || [])) body.template_ids = form.templateIds
      if (group !== (profile.allowed_ad_group || null)) body.allowed_ad_group = group
      if (offerDefault && form.isDefault) body.is_default = true
      res = Object.keys(body).length ? await windowsProfilesService.update(profile.id, body) : { data: profile }
    }
    // Held before the next read: a read that fails must leave a profile to put, never a second POST
    const saved = dataOf(res)
    setProfile(saved)
    setProfileId(saved.id)
    onResume?.({ profileId: saved.id })
    await prepare(3, { profileId: saved.id })
    goTo(3, noticesOf(res).map((text) => ({ tone: 'warn', text })))
  })

  const renderProfile = () => (
    <div className="form-fields">
      {profile && <div className="field full"><Notice role="status">{t(`${P}profileResumed`, { name: profile.name })}</Notice></div>}
      <Input id="forest-wizard-profile-name" label={t('xcepWstep.profileName')} value={form.name} maxLength={100} required disabled={busy}
        onChange={(e) => setField('name')(e.target.value)} />
      <Input id="forest-wizard-profile-realm" label={t('xcepWstep.realm')} value={realmOf(connectorOf()) || ''} readOnly />
      <Select id="forest-wizard-profile-ca" label={t('xcepWstep.issuingCa')} value={form.ca} onChange={setField('ca')} options={caOptions}
        placeholder={t('xcepWstep.selectCa')} hint={unlisted > 0 ? t('cas.notListedForSigning', { count: unlisted }) : undefined} />
      <Input id="forest-wizard-profile-group" label={t('xcepWstep.allowedGroup')} value={form.group} hint={t('xcepWstep.allowedGroupHelp')}
        onChange={(e) => setField('group')(e.target.value)} disabled={busy} />
      <fieldset className="field full">
        <legend>{t('xcepWstep.templates')}</legend>
        <small>{t(`${P}templatesNone`)}</small>
        {templatesUnreadable ? <p className="muted small">{t(`${P}templatesUnreadable`)}</p>
          : activeTemplates.length === 0 ? <p className="muted small">{t('xcepWstep.noTemplates')}</p> : (
          <div className="columns-list">
            {activeTemplates.map((tpl) => (
              <label key={tpl.id} className="checkbox-line">
                <input type="checkbox" checked={form.templateIds.includes(tpl.id)} disabled={busy}
                  onChange={() => setField('templateIds')(form.templateIds.includes(tpl.id) ? form.templateIds.filter((x) => x !== tpl.id) : [...form.templateIds, tpl.id])} />
                {tpl.name}
                {tpl.autoenroll_enabled && <> <Pill label={t(`${P}autoenroll`)} /></>}
              </label>
            ))}
          </div>
        )}
      </fieldset>
      {!templatesUnreadable && autoenrollTemplates.length === 0 && (
        <div className="field full" data-testid="forest-wizard-no-autoenroll">
          <Notice tone="warn" role="status">
            {t(`${P}noAutoenroll`)}{' '}<Link className="text-link" to="/templates">{t(`${P}templatesLink`)}</Link>
          </Notice>
        </div>
      )}
      <p className="field full small">{t(`${P}machineTemplate`)}</p>
      {offerDefault && (
        <div className="field full">
          <label className="checkbox-line">
            <input type="checkbox" id="forest-wizard-default" checked={form.isDefault} onChange={(e) => setField('isDefault')(e.target.checked)} disabled={busy} />
            {t('xcepWstep.makeDefault')}
          </label>
          <small>{t('xcepWstep.makeDefaultHelp')}</small>
        </div>
      )}
      <p className="field full small muted">{t(`${P}profileElsewhere`)}</p>
    </div>
  )

  // ── Step 4: keytab ──
  const spn = parseSpn(settings?.kerberos_spn)
  // A saved SPN the commands would not carry (short host, port): said, never composed
  const spnUnexpected = Boolean(spn) && !stationCommands({ service: spn.service, host: spn.host })
  const spnUnexpectedNotice = spnUnexpected && (
    <div className="field full"><Notice tone="warn" role="status">{t(`${P}spnUnexpected`, { spn: settings.kerberos_spn })}</Notice></div>
  )
  const forestRealm = profile?.realm || ''
  const realmBad = Boolean(realmProblem(forestRealm))
  const accountProblem = accountNameProblem(account)
  const commandValues = { service: spn?.service, host: spn?.host, realm: forestRealm, account }
  const commands = !spn || realmBad ? null : tool === 'ktpass' ? ktpassCommands(commandValues) : ktutilCommands({ ...commandValues, kvno, salt })
  const foreign = preview?.foreign_entries || []
  const noAes = Boolean(preview && (preview.keytab_entries || []).some((e) => Number(e.enctype) !== AES256))

  const pickKeytab = (file) => {
    setKeytabError('')
    setPreview(null)
    if (file && file.size > KEYTAB_MAX) { setKeytabFile(null); setKeytabError(t('xcepWstep.keytabTooLarge')); return }
    setKeytabFile(file)
    if (!file) return
    // A dry run: the entries by realm are shown before anything is stored
    run(async () => { setPreview(dataOf(await windowsProfilesService.uploadKeytab(profile.id, file, { dryRun: true }))) })
  }

  const nextKeytab = () => run(async () => {
    if (keytabFile) {
      if (foreign.length) { setError(t('xcepWstep.keytabForeign', { entries: foreign.join(', ') })); return }
      await windowsProfilesService.uploadKeytab(profile.id, keytabFile)
      await prepare(LAST)
      goTo(LAST, [{ tone: 'success', text: t(`${P}keytabUploaded`) }, { tone: 'success', text: t(`${P}keytabDelete`) }])
      return
    }
    if (!profile?.keytab_set) { setError(t(`${P}keytabRequired`)); return }
    await prepare(LAST)
    goTo(LAST)
  })

  const ktpassNotes = { account: [`${P}ktpass.accountNote`, `${P}ktpass.passwordRefused`], setspn: [`${P}ktpass.setspnNote`],
    ktpass: [`${P}ktpass.ktpassNote`, `${P}ktpass.secretOutput`, `${P}ktpass.lastFile`], check: [`${P}ktpass.checkNote`] }
  const ktutilNotes = { setspn: [`${P}ktutil.setspnNote`], salt: [`${P}ktutil.saltNote`], addent: [`${P}ktutil.ktutilNote`] }
  const notesOf = tool === 'ktpass' ? ktpassNotes : ktutilNotes
  // wkt and quit follow addent in the same ktutil session: no place of their own
  const whereOf = { account: 'dc', setspn: 'dc', ktpass: 'dc', check: 'dc', salt: 'linux', addent: 'linux' }

  const renderKeytab = () => (
    <div className="form-fields">
      {fips && profile?.kerberos_refusal && (
        <div className="field full"><Notice tone="warn" role="status">{profile.kerberos_refusal}</Notice></div>
      )}
      <fieldset className="field full">
        <legend>{t(`${P}tool`)}</legend>
        <div className="segmented" role="group" aria-label={t(`${P}tool`)}>
          {['ktpass', 'ktutil'].map((id) => (
            <button key={id} type="button" aria-pressed={tool === id} onClick={() => { setTool(id); onResume?.({ tool: id }) }}>{t(`${P}tool_${id}`)}</button>
          ))}
        </div>
      </fieldset>
      <Input id="forest-wizard-account" label={t(`${P}account`)} value={account} spellCheck={false} autoComplete="off"
        onChange={(e) => setAccount(e.target.value)} onBlur={() => onResume?.({ account })} hint={t(`${P}accountHint`)}
        error={accountProblem ? t(`${P}accountProblem.${accountProblem}`) : undefined} />
      {tool === 'ktutil' && (
        <>
          <Input id="forest-wizard-kvno" label={t(`${P}kvno`)} value={kvno} inputMode="numeric" hint={t(`${P}kvnoHint`)}
            onChange={(e) => setKvno(e.target.value)} error={kvno && kvnoProblem(kvno) ? t(`${P}kvnoProblem`) : undefined} />
          <Input id="forest-wizard-salt" label={t(`${P}salt`)} value={salt} spellCheck={false} autoComplete="off" hint={t(`${P}saltHint`)}
            onChange={(e) => setSalt(e.target.value)} error={salt && saltProblem(salt) ? t(`${P}saltProblem`) : undefined} />
        </>
      )}
      {!spn && <div className="field full"><Notice tone="warn" role="status">{t(`${P}spnMissing`)}</Notice></div>}
      {spn && realmBad && <div className="field full"><Notice tone="warn" role="status">{t(`${P}realmUnexpected`, { realm: forestRealm })}</Notice></div>}
      {spnUnexpectedNotice}
      {commands && (
        <div className="field full" data-testid="forest-wizard-commands" style={BLOCKS_STYLE}>
          {commands.map((block) => (
            <div key={block.id} className="field full">
              {whereOf[block.id] && <p className="small"><strong>{t(`${P}where.${whereOf[block.id]}`)}</strong>{' '}{(notesOf[block.id] || []).map((k) => t(k, { account, realm: forestRealm })).join(' ')}</p>}
              <CommandBlock text={block.text} label={t(`${P}blockLabel.${block.id}`)} wrap testId={`forest-wizard-cmd-${block.id}`} />
            </div>
          ))}
          {tool === 'ktutil' && commands.length < 3 && <p className="small muted">{t(`${P}ktutil.waiting`)}</p>}
        </div>
      )}
      <fieldset className="field full">
        <legend>
          {t('xcepWstep.keytab')}{' '}
          {profile?.keytab_set ? <Pill tone="good" label={t('xcepWstep.keytabSet')} /> : <Pill tone="warn" label={t('xcepWstep.keytabNotSet')} />}
        </legend>
        {profile?.keytab_entries?.length > 0 && <KeytabEntries entries={profile.keytab_entries} profileRealm={profile.realm} />}
        <div className="field">
          <label htmlFor="forest-wizard-keytab">{profile?.keytab_set ? t(`${P}keytabReplace`) : t('xcepWstep.keytabReplace')}</label>
          <input id="forest-wizard-keytab" type="file" accept=".keytab,.kt" disabled={busy || undefined}
            aria-invalid={keytabError ? 'true' : undefined} onChange={(e) => pickKeytab(e.target.files?.[0] || null)} />
          {keytabFile && <small>{t('xcepWstep.keytabSelected', { name: keytabFile.name })}</small>}
          {keytabError && <FieldError id="err-forest-wizard-keytab" message={keytabError} />}
        </div>
        {preview && (
          <>
            <small>{t('xcepWstep.keytabPreview')}</small>
            <KeytabEntries entries={preview.keytab_entries} profileRealm={preview.profile_realm} />
            {foreign.length > 0 && <Notice tone="bad">{t('xcepWstep.keytabForeign', { entries: foreign.join(', ') })}</Notice>}
            {noAes && <Notice tone="warn" role="status">{t(`${P}keytabNoAes`)}</Notice>}
          </>
        )}
      </fieldset>
    </div>
  )

  // ── Step 5: stations ──
  const profileConnector = useMemo(() => {
    const c = connectors.find((x) => sameId(x.id, profile?.connector_id))
    if (c) return c
    // Without read:ad_connector, the profile's own view of its connector
    return profile?.connector_id ? { enabled: profile.connector_enabled, health_fresh: true, health: { state: profile.connector_health } } : null
  }, [connectors, profile])
  const readiness = forestReadiness(settings, profile, profileConnector, templates, { templatesUnknown: templatesUnreadable })
  const offered = profile?.template_ids?.length ? autoenrollTemplates.filter((tpl) => profile.template_ids.includes(tpl.id)) : autoenrollTemplates
  const station = spn ? stationCommands({ service: spn.service, host: spn.host, url: policyUrl.trim(), template: offered[0]?.name }) : null
  const issuingCa = cas.find((ca) => ca.refid === profile?.issuing_ca_refid)

  const renderStations = () => (
    <div className="form-fields">
      {profile && (profile.kerberos_refusal == null
        ? <div className="field full"><Notice tone="success" role="status">{t(`${P}kerberosServed`, { realm: profile.realm })}</Notice></div>
        : <div className="field full" data-testid="forest-wizard-refusal"><Notice tone="bad" role="status">{profile.kerberos_refusal}</Notice></div>)}
      <fieldset className="field full">
        <legend>{t(`${P}readiness`)}</legend>
        <div data-testid="forest-wizard-readiness">
          <RecordList>
            {readiness.map((item) => (
              <RecordRow key={item.key} title={t(`${P}ready.${item.key}`)}
                badge={item.ok ? <Pill tone="good" label={t('common.ok')} />
                  : item.unknown ? <Pill label={t('common.unknown')} /> : <Pill tone="warn" label={t(`${P}todo`)} />} />
            ))}
          </RecordList>
        </div>
        {templatesUnreadable && <p className="muted small">{t(`${P}templatesUnreadable`)}</p>}
        <div className="actions"><Btn icon="refresh" id="forest-wizard-recheck-stations" onClick={() => run(() => prepare(LAST))} disabled={busy || undefined}>{t(`${P}checkAgain`)}</Btn></div>
      </fieldset>
      <div className="field full">
        <Input id="forest-wizard-policy-url" full label={t(`${P}policyUrl`)} value={policyUrl} onChange={(e) => setPolicyUrl(e.target.value)}
          hint={t(`${P}policyUrlHint`)} spellCheck={false} autoComplete="off" />
        <CommandBlock text={policyUrl.trim()} label={t(`${P}policyUrl`)} wrap testId="forest-wizard-policy-url-copy" />
      </div>
      <fieldset className="field full">
        <legend>{t(`${P}gpo`)}</legend>
        <p className="small" data-testid="forest-wizard-gpo-where">{withNames(t, `${P}gpoWhere`)}</p>
        <ol className="small" data-testid="forest-wizard-gpo">
          <li>{withNames(t, `${P}gpoPolicy`)}</li>
          <li>{withNames(t, `${P}gpoAuto`)}</li>
          <li>
            {withNames(t, `${P}gpoRoots`)}
            {issuingCa && <>{' '}<Link className="text-link" to={`/cas/${issuingCa.id}`}>{issuingCa.descr || issuingCa.common_name}</Link></>}
          </li>
        </ol>
      </fieldset>
      {spnUnexpectedNotice}
      {station && (
        <fieldset className="field full" data-testid="forest-wizard-station" style={BLOCKS_STYLE}>
          <legend>{t(`${P}stationCheck`)}</legend>
          {station.map((block) => (
            <div key={block.id} className="field full">
              <p className="small">{t(`${P}station.${block.id}`)}</p>
              <CommandBlock text={block.text} label={t(`${P}blockLabel.${block.id}`)} wrap testId={`forest-wizard-station-${block.id}`} />
            </div>
          ))}
        </fieldset>
      )}
      <div className="field full">
        <TextLines className="small" text={t(`${P}stationErrors`)} />
        {can('read:audit') && <Link className="text-link" id="forest-wizard-audit" to={AUDIT_REFUSALS}>{t(`${P}auditLink`)}</Link>}
      </div>
    </div>
  )

  // A failed connector test shows at the head of the step, its choices with it; going on past an
  // untested draft creates the connector, a write for the write guard
  const verdict = step === 1 && connVerdict ? (
    <TestVerdict message={connVerdict.message} busy={busy} continueWrite={connVerdict.kind === 'values'} onFix={() => setConnVerdict(null)} onContinue={forceConnector}>
      {connVerdict.kind === 'existing' && <>{' '}<Link className="text-link" to="/windows?tab=adConnector">{t(`${P}connectorFixLink`)}</Link></>}
    </TestVerdict>
  ) : null

  const stepLabels = [t(`${P}stepSettings`), t(`${P}stepConnector`), t(`${P}stepProfile`), t(`${P}stepKeytab`), t(`${P}stepStations`)]
  const bodies = [renderSettings, renderConnector, renderProfile, renderKeytab, renderStations]
  const nexts = [nextSettings, nextConnector, nextProfile, nextKeytab]
  // The settings step writes only what is not on yet
  const settingsMove = settings && ((!settings.xcep_enabled && xcepOn) || ('wstep_enabled' in settings && !settings.wstep_enabled && wstepOn && canWstep)
    || (!settings.kerberos_enabled && kerberosOn) || (!spnLocked && !sameSpn(settings.kerberos_spn, host, spnService)))
  const nextAct = [
    settingsMove ? 'saveSettings' : undefined,
    creating ? (createdConnector ? 'saveTest' : 'createTest') : canWriteConnectors ? 'test' : undefined,
    profile ? 'saveProfile' : 'createProfile',
    keytabFile ? 'uploadKeytab' : undefined,
  ][step]
  const nextDisabled = (step === 0 && (!settings || libraryMissing))
    || (step === 1 && !choosable)
    || (step === 3 && (!profile || foreign.length > 0))

  return (
    <WizardDialog title={t(`${P}title`)} testId="windows-forest-wizard" steps={stepLabels} step={step} progressLabel={t(`${P}progress`)}
      busy={busy} onGo={go} onClose={close} titleId="forest-wizard-step-title" intro={t(`${P}intro${step}`)}
      carried={carried.lines.length > 0 && carried.lines.map((line) => <span key={line} style={{ display: 'block' }}>{line}</span>)}
      carriedTone={carried.tone} error={error} errorId="forest-wizard-error" problem={verdict} problemKeys={[connVerdict]}
      problemTestId="forest-wizard-problem" onPrevious={() => go(step - 1)} onNext={nexts[step]} nextAct={nextAct} nextId="forest-wizard-next"
      nextDisabled={nextDisabled} onFinish={() => { onResume?.({ step: 0, connectorId: null, profileId: null }); onClose?.() }} finishId="forest-wizard-finish">
      {bodies[step]()}
    </WizardDialog>
  )
}

