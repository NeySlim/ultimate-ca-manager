/**
 * A first hierarchy in one dialog of four steps: the protocol address, the root, the issuing CA, the
 * check. Each step saves with the routes the other views use when Suivant is pressed, so closing keeps
 * what exists and a reopening picks it up (`resume`, held by the page). The root's pointers are on
 * before the issuing CA is signed: its certificate copies them once, at its signature.
 */
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { WizardDialog, useWizardRun } from '../../components/atelier/WizardDialog'
import { CommandBlock } from '../../components/atelier/CommandBlock'
import { Btn, TextLink } from '../../components/atelier/Btn'
import { Pill } from '../../components/atelier/Pill'
import { ChoiceField, Input, Notice, Select } from '../../components/atelier/Form'
import { casService, crlService, settingsService } from '../../services'
import { usePermission, useWebSocket } from '../../hooks'
import { formatDate } from '../../lib/utils'
import { dnLabel } from '../../lib/dnLabel'
import { POLICY_DIGESTS, caKeyLabel, isAllowed, useEffectiveAlgorithms } from '../../lib/policyAlgorithms'
import { COMPLIANCE_PROFILE_NAMES, limitsWithProfile, useComplianceDefault, useComplianceProfiles } from '../../lib/complianceProfiles'
import { algorithmForKeyType, algorithmName, findAlgorithm, isBrainpool } from '../../lib/keyAlgorithms'
import { VALIDITY_YEAR_PRESETS, allowedCaKeys, caSchemeChoices, pastProfileHorizon, rsaShortPastHorizon } from '../../lib/caKeyChoices'
import { nameOfCA } from './caTree'
import {
  POINTERS, cabfRoots, eligibleIssuing, eligibleRoots, pointerActive, pointerPatch, pointerReport, pointersElsewhere, primaryUrl,
  subjectProblem,
} from './pkiSetup'

const P = 'cas.pkiWizard.'
const LAST = 3
const ROOT_KEY = 'RSA-3072'
const ALL_ON = { cdp: true, ocsp: true, aia: true }
const POINTER_KEYS = { cdp: 'pointerCdp', ocsp: 'pointerOcsp', aia: 'pointerAia' }
const STATE_TONES = { present: 'good', https: 'warn', missing: 'bad', notRequested: 'muted' }

const dataOf = (res) => res?.data ?? res
const sameId = (a, b) => a != null && b != null && String(a) === String(b)
const yearsMs = (years) => years * 365 * 86400000
const emptySubject = { commonName: '', organization: '', country: '' }

/** The keys a CA creation may take here, the policies and profile in force: same rules as the full form. */
function useKeyLimits({ caId, profileName, enabled }) {
  const policy = useEffectiveAlgorithms({ caId, enabled })
  const profiles = useComplianceProfiles({ enabled })
  const limits = useMemo(() => limitsWithProfile(policy, profiles[profileName]), [policy, profiles, profileName])
  const keys = useMemo(() => allowedCaKeys({ ...policy, ...limits })
    .map(([algo, size]) => findAlgorithm(caKeyLabel(algo, size))).filter(Boolean), [policy, limits])
  const digests = POLICY_DIGESTS.filter((d) => isAllowed(limits.allowedDigests, d))
  return { ...limits, keys, digests }
}

/** What a creation form of this dialog may send: the key, its scheme, and why the full form must take over. */
function creationPlan({ limits, picked, preferred }) {
  const labels = limits.keys.map((k) => k.label)
  const label = labels.includes(picked) ? picked : labels.includes(preferred) ? preferred : labels[0] || null
  const row = findAlgorithm(label)
  const keyIsRsa = row?.family === 'RSA'
  const schemes = caSchemeChoices({ pssAvailable: keyIsRsa, allowedSchemes: limits.allowedSchemes })
  const noScheme = keyIsRsa && schemes.length === 0
  const noDigest = row?.digest != null && limits.digests.length === 0
  const blocked = limits.requireHsm ? 'requireHsm' : !labels.length || noScheme || noDigest ? 'policyBlocks' : null
  return { label, row, scheme: keyIsRsa ? schemes[0] : null, blocked }
}

const keyBody = (row) => {
  const [keyAlgo, size] = row.ca
  return { keyAlgo, keySize: /^\d+$/.test(size) ? parseInt(size, 10) : size }
}

export default function PkiSetupWizard({
  cas = [], resume = {}, onResume, onClose, onFinish, onOpenFull, onOpenImport, canImport = false,
}) {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const { muteToasts } = useWebSocket()
  const canEditAddress = hasPermission('write:settings') && hasPermission('admin:settings')
  const canCheckAddress = hasPermission('write:settings')
  const canCrl = hasPermission('write:crl')

  // What the dialog created or changed joins the page's list until the page reads it again at the close
  const [list, setList] = useState(cas)
  const keep = (ca) => setList((all) => (all.some((c) => sameId(c.id, ca.id)) ? all.map((c) => (sameId(c.id, ca.id) ? { ...c, ...ca } : c)) : [...all, ca]))
  const byId = (id) => list.find((c) => sameId(c.id, id)) || null

  const roots = eligibleRoots(list)
  const firstRoot = () => (roots.find((c) => sameId(c.id, resume.rootId)) || roots[0])?.id ?? null
  const [rootId, setRootId] = useState(firstRoot)
  // What the dialog created is restored only if it is still the pre-choice: an ineligible or foreign one is forgotten
  const [createdRootId, setCreatedRootId] = useState(() => (sameId(resume.createdRootId, rootId) ? rootId : null))
  const children = eligibleIssuing(list, rootId)
  const firstIssuing = (under = rootId) => {
    const kids = eligibleIssuing(list, under)
    return (kids.find((c) => sameId(c.id, resume.issuingId)) || kids[0])?.id ?? null
  }
  const [issuingId, setIssuingId] = useState(() => firstIssuing())
  const [createdIssuingId, setCreatedIssuingId] = useState(() => (sameId(resume.createdIssuingId, issuingId) ? issuingId : null))

  // Never past a step whose prerequisites are missing
  const [step, setStep] = useState(() => {
    let s = Math.min(Math.max(Number(resume.step) || 0, 0), LAST)
    if (s >= 2 && rootId == null) s = 1
    if (s >= LAST && issuingId == null) s = 2
    return s
  })
  const { busy, error, setError, run, requestClose } = useWizardRun()
  const [carried, setCarried] = useState([])
  const [lost, setLost] = useState(null)

  const goTo = (next, notes = []) => {
    setError('')
    setLost(null)
    setCarried(notes)
    setStep(next)
    onResume?.({ step: next })
  }
  const close = () => requestClose(onClose)

  // ── Step 1: the protocol address ──
  const [endpoints, setEndpoints] = useState(null)
  const [readError, setReadError] = useState('')
  const [editing, setEditing] = useState(false)
  const [address, setAddress] = useState('')
  const [check, setCheck] = useState(null)
  const stored = endpoints?.protocol?.base_url || ''
  const effective = endpoints?.protocol?.effective_url || ''
  const httpPort = Number(endpoints?.protocol?.http_protocol_port) || 0

  const readEndpoints = async () => {
    const data = dataOf(await settingsService.getPublicEndpoints()) || {}
    setEndpoints(data)
    return data
  }
  useEffect(() => {
    let alive = true
    settingsService.getPublicEndpoints().then((res) => {
      if (!alive) return
      const data = dataOf(res) || {}
      setEndpoints(data)
      setAddress(data.protocol?.base_url || '')
      // Without an address no later step can keep its promise: back to the first
      if (!data.protocol?.effective_url) {
        setEditing(true)
        setStep((s) => (s > 0 ? 0 : s))
      }
    }).catch((e) => { if (alive) setReadError(e?.message || t('messages.errors.loadFailed.generic')) })
    return () => { alive = false }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const nextAddress = () => run(async () => {
    if (!endpoints) {
      const data = await readEndpoints()
      setReadError('')
      if (!data.protocol?.effective_url) { setEditing(true); setAddress(data.protocol?.base_url || ''); return }
      goTo(1)
      return
    }
    const typed = address.trim()
    if (editing && canEditAddress && typed !== stored) {
      if (!typed) { setError(t(`${P}addressRequired`)); return }
      await settingsService.updateBulk({ protocol_base_url: typed })
      setCheck(null)
      const data = await readEndpoints()
      setAddress(data.protocol?.base_url || typed)
      if (!data.protocol?.effective_url) { setError(t(`${P}addressStillMissing`)); return }
      setEditing(false)
      goTo(1)
      return
    }
    if (!effective) { setError(t(canEditAddress ? `${P}addressRequired` : `${P}addressMissing`)); return }
    goTo(1)
  })

  const runCheck = () => run(async () => {
    const data = dataOf(await settingsService.preflightPublicEndpoints()) || {}
    setCheck((data.checks || []).find((c) => c.label === 'protocol') || { label: 'protocol', dns: 'skip', tls: 'skip', detail: '' })
  })

  // ── Step 2: the root ──
  const [rootMode, setRootMode] = useState(roots.length ? 'existing' : 'new')
  const [rootForm, setRootForm] = useState(emptySubject)
  const [rootKey, setRootKey] = useState(null)
  const [rootYears, setRootYears] = useState(10)
  const [rootWanted, setRootWanted] = useState(ALL_ON)
  const defaultProfile = useComplianceDefault({ enabled: true })
  const rootLimits = useKeyLimits({ caId: null, profileName: defaultProfile, enabled: true })
  const rootPlan = creationPlan({ limits: rootLimits, picked: rootKey, preferred: ROOT_KEY })
  const root = byId(rootId)
  const rootCreating = rootMode === 'new' && !createdRootId
  const rootFrozen = createdRootId != null && sameId(createdRootId, rootId)
  // The CRL of a CA the dialog creates is on from its creation: the server turns it on with an address
  const rootTargets = { ...rootWanted, ...(rootCreating || rootFrozen ? { cdp: true } : {}) }

  const nextRoot = () => run(async () => {
    let current = root
    if (rootCreating) {
      const problem = subjectProblem(rootForm)
      if (problem) { setError(t(`${P}${problem}`)); return }
      if (rootPlan.blocked) { setError(t(`${P}${rootPlan.blocked}`)); return }
      muteToasts()
      current = dataOf(await casService.create({
        type: 'root', commonName: rootForm.commonName.trim(), organization: rootForm.organization.trim(),
        country: rootForm.country, ...keyBody(rootPlan.row), validityYears: rootYears,
        ...(rootPlan.scheme ? { signatureScheme: rootPlan.scheme } : {}),
      }))
      keep(current)
      setCreatedRootId(current.id)
      setRootId(current.id)
      setRootMode('existing')
      setIssuingId(null)
      setIssuingMode('new')
      setCreatedIssuingId(null)
      onResume?.({ rootId: current.id, createdRootId: current.id, issuingId: null, createdIssuingId: null })
    } else if (!current) { setError(t(`${P}rootChoose`)); return }
    const patch = pointerPatch(current, rootTargets)
    if (Object.keys(patch).length) keep(dataOf(await casService.update(current.id, patch)) || { id: current.id })
    onResume?.({ rootId: current.id })
    goTo(2)
  })

  // ── Step 3: the issuing CA ──
  const [issuingMode, setIssuingMode] = useState(() => (eligibleIssuing(list, rootId).length ? 'existing' : 'new'))
  const [issuingForm, setIssuingForm] = useState({ commonName: '', organization: null, country: null })
  const [issuingKey, setIssuingKey] = useState(null)
  const [issuingYears, setIssuingYears] = useState(5)
  const [issuingWanted, setIssuingWanted] = useState(ALL_ON)
  const issuingProfile = COMPLIANCE_PROFILE_NAMES.includes(root?.compliance_profile) ? root.compliance_profile : defaultProfile
  const issuingLimits = useKeyLimits({ caId: rootId, profileName: issuingProfile, enabled: step >= 1 && rootId != null })
  const rootKeyLabel = algorithmForKeyType(root?.key_type)?.label || null
  const issuingPlan = creationPlan({ limits: issuingLimits, picked: issuingKey, preferred: rootKeyLabel })
  const issuingSubject = {
    commonName: issuingForm.commonName,
    organization: issuingForm.organization ?? (root?.organization || ''),
    country: issuingForm.country ?? (root?.country || ''),
  }
  const issuing = byId(issuingId)
  const issuingCreating = (issuingMode === 'new' || !children.length) && !createdIssuingId
  const issuingFrozen = createdIssuingId != null && sameId(createdIssuingId, issuingId)
  const issuingTargets = { ...issuingWanted, ...(issuingCreating || issuingFrozen ? { cdp: true } : {}) }
  const rootEnd = root?.valid_to && !root.no_expiry ? Date.parse(root.valid_to) : NaN
  const boundByRoot = issuingCreating && Number.isFinite(rootEnd) && Date.now() + yearsMs(issuingYears) > rootEnd

  // A root chosen anew brings its own children and their pre-choice; an issuing CA created under another is forgotten
  const pickRoot = (id) => {
    setRootId(id)
    const kid = firstIssuing(id)
    setIssuingId(kid)
    setIssuingMode(kid != null ? 'existing' : 'new')
    setCreatedIssuingId(null)
    onResume?.({ issuingId: kid, createdIssuingId: null })
    setError('')
  }

  const firstCrl = async (cas) => {
    const notes = []
    for (const ca of cas) {
      if (ca.crlStatus === 'Active') continue
      try {
        await crlService.regenerate(ca.id)
      } catch (e) {
        notes.push({ key: `crl-${ca.id}`, text: t(`${P}crlFailed`, { name: nameOfCA(ca), message: e?.message || '' }) })
      }
    }
    return notes
  }

  // The root as the server holds it now, never the copy of the step before; null when a pointer asked is gone
  const rootStillPublishing = async () => {
    const fresh = dataOf(await casService.getById(root.id)) || {}
    keep(fresh)
    const gone = POINTERS.filter((p) => rootTargets[p] && !pointerActive(fresh, p))
    setLost(gone.length ? gone : null)
    return gone.length ? null : fresh
  }

  const nextIssuing = () => run(async () => {
    if (!root) { setError(t(`${P}rootChoose`)); return }
    const fresh = await rootStillPublishing()
    if (!fresh) return
    let current = issuing
    let detail = null
    const created = issuingCreating || issuingFrozen
    if (issuingCreating) {
      const problem = subjectProblem(issuingSubject, fresh)
      if (problem) { setError(t(`${P}${problem}`)); return }
      if (issuingPlan.blocked) { setError(t(`${P}${issuingPlan.blocked}`)); return }
      muteToasts()
      current = dataOf(await casService.create({
        type: 'intermediate', parentCAId: root.id, commonName: issuingSubject.commonName.trim(),
        organization: issuingSubject.organization.trim(), country: issuingSubject.country,
        ...keyBody(issuingPlan.row), validityYears: issuingYears,
        ...(issuingProfile ? { complianceProfile: issuingProfile } : {}),
        ...(issuingPlan.scheme ? { signatureScheme: issuingPlan.scheme } : {}),
      }))
      keep(current)
      setCreatedIssuingId(current.id)
      setIssuingId(current.id)
      setIssuingMode('existing')
      onResume?.({ issuingId: current.id, createdIssuingId: current.id })
    } else if (!current) { setError(t(`${P}issuingChoose`)); return }
    const patch = pointerPatch(current, issuingTargets)
    if (Object.keys(patch).length) keep(dataOf(await casService.update(current.id, patch)) || { id: current.id })
    onResume?.({ issuingId: current.id })
    // The first CRLs: a failure does not stop, it is carried to the check
    let notes = []
    if (canCrl) {
      // A CA created here has no CRL yet; an existing one says whether it has
      if (!created) detail = dataOf(await casService.getById(current.id).catch(() => null))
      notes = await firstCrl([fresh, { ...current, crlStatus: detail?.crlStatus }])
    }
    goTo(LAST, notes)
  })

  // ── Step 4: the check ──
  const [report, setReport] = useState(null)
  useEffect(() => {
    if (step !== LAST || issuingId == null || rootId == null) return undefined
    let alive = true
    setReport(null)
    Promise.all([casService.getById(issuingId), casService.getById(rootId)])
      .then(([i, r]) => { if (alive) setReport({ issuing: dataOf(i) || {}, root: dataOf(r) || {} }) })
      .catch((e) => { if (alive) setError(e?.message || t('messages.errors.loadFailed.generic')) })
    return () => { alive = false }
  }, [step, issuingId, rootId]) // eslint-disable-line react-hooks/exhaustive-deps

  // Keys written whole: the guide's check of bold labels finds them in the source
  const stepLabels = [t('cas.pkiWizard.stepAddress'), t('cas.pkiWizard.stepRoot'), t('cas.pkiWizard.stepIssuing'), t('cas.pkiWizard.stepCheck')]
  const pointerName = (p) => t(`${P}${POINTER_KEYS[p]}`)
  const yearOptions = VALIDITY_YEAR_PRESETS.map((y) => ({ value: String(y), label: t('cas.yearsValidity', { count: y }) }))
  const dateOf = (iso) => formatDate(iso, { time: false })

  // ── Rendering ──
  const renderAddress = () => {
    const base = effective.replace(/\/+$/, '')
    const ca = `<${t(`${P}caPlaceholder`)}>`
    const showField = canEditAddress && (editing || !effective)
    return (
      <div className="form-fields">
        {readError && <div className="field full"><Notice tone="bad" role="alert">{readError}</Notice></div>}
        {endpoints && effective && (
          <div className="field full">
            <span>{t(`${P}addressCurrent`)}</span>
            <CommandBlock text={base} label={t(`${P}addressCurrent`)} wrap testId="pki-wizard-address" />
            <small>{t(`${P}addressForms`)}</small>
            <ul className="wizard-forms" data-testid="pki-wizard-forms">
              <li><span>{pointerName('cdp')}</span> <span className="wizard-url"><code>{`${base}/cdp/${ca}.crl`}</code></span></li>
              <li><span>{pointerName('ocsp')}</span> <span className="wizard-url"><code>{`${base}/ocsp`}</code></span></li>
              <li><span>{pointerName('aia')}</span> <span className="wizard-url"><code>{`${base}/ca/${ca}.cer`}</code></span></li>
            </ul>
            {canEditAddress && !editing && (
              <TextLink onClick={() => { setEditing(true); setAddress(stored) }}>{t(`${P}addressEdit`)}</TextLink>
            )}
          </div>
        )}
        {endpoints && !effective && (
          <div className="field full" data-testid="pki-wizard-address-missing">
            <Notice tone="warn" role="status">
              {t(`${P}addressMissing`)} {t(httpPort > 0 ? `${P}addressFallbackPort` : `${P}addressFallbackLoop`)}
              {!canEditAddress && <>{' '}{t(`${P}addressAskAdmin`)}{' '}<TextLink to="/settings?tab=general" onClick={close}>{t(`${P}addressSettingsLink`)}</TextLink></>}
            </Notice>
          </div>
        )}
        {endpoints && showField && (
          <>
            <Input id="pki-wizard-address-field" label={t(`${P}addressField`)} full value={address} placeholder="http://pki.example.com"
              hint={t(`${P}addressHint`)} onChange={(e) => setAddress(e.target.value)} disabled={busy} />
            {(stored || list.length > 0) && <div className="field full"><Notice role="status">{t(`${P}addressGlobal`)}</Notice></div>}
          </>
        )}
        {endpoints && stored && canCheckAddress && (
          <div className="field full">
            <Btn icon="search" write onClick={runCheck} disabled={busy || undefined} data-action="pki-wizard-check">{t(`${P}check`)}</Btn>
            {check && (
              <div className="small" data-testid="pki-wizard-check" style={{ display: 'grid', gap: 6, marginTop: 8 }}>
                <span style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
                  <span>{t(`${P}checkDns`)}</span> <StatusPill status={check.dns} t={t} />{' '}
                  <span>{t(`${P}checkHttp`)}</span> <StatusPill status={check.tls} t={t} />
                </span>
                {check.detail && <span className="muted wizard-url">{check.detail}</span>}
              </div>
            )}
            <small>{t(`${P}checkNote`)}</small>
          </div>
        )}
      </div>
    )
  }

  const pointerBoxes = ({ id, ca, created, wanted, setWanted, legend }) => (
    <fieldset className="field full" data-testid={`${id}-pointers`}>
      <legend>{legend}</legend>
      {POINTERS.map((p) => {
        const forced = p === 'cdp' && created
        // What the CA already publishes is shown on and fixed: the dialog never turns a pointer off
        const active = !!ca && pointerActive(ca, p)
        const checked = forced || active || !!wanted[p]
        return (
          <div key={p}>
            <label className="checkbox-line">
              <input type="checkbox" id={`${id}-${p}`} checked={checked} disabled={forced || active || busy}
                onChange={(e) => setWanted((w) => ({ ...w, [p]: e.target.checked }))} />
              {pointerName(p)}
              {forced && <small className="muted"> ({t(`${P}crlServer`)})</small>}
            </label>
            {!checked && <small className="warn" data-testid={`${id}-${p}-off`}>{t(`${P}unchecked`)}</small>}
          </div>
        )
      })}
    </fieldset>
  )

  const keyOptions = (limits) => limits.keys.map((row) => ({ value: row.label, label: algorithmName(row, t) }))

  const subjectFields = (id, form, set, disabled) => (
    <>
      <Input id={`${id}-cn`} label={dnLabel(t, 'commonName')} required maxLength={64} value={form.commonName} disabled={disabled}
        onChange={(e) => set({ commonName: e.target.value })} autoComplete="off" />
      <Input id={`${id}-o`} label={dnLabel(t, 'organization')} value={form.organization} disabled={disabled}
        onChange={(e) => set({ organization: e.target.value })} autoComplete="off" />
      <Input id={`${id}-c`} label={dnLabel(t, 'country')} maxLength={2} value={form.country} disabled={disabled} short
        onChange={(e) => set({ country: e.target.value.toUpperCase() })} autoComplete="off" />
    </>
  )

  const warnings = (plan, years, limits) => {
    const days = years * 365
    return (
      <>
        {isBrainpool(plan.label) && <div className="field full"><Notice tone="warn">{t('common.keyGroups.brainpoolWarning')}</Notice></div>}
        {pastProfileHorizon(limits.horizons[plan.label], days) && (
          <div className="field full"><Notice tone="warn">{t('cas.create.profileHorizon', { key: plan.label, date: limits.horizons[plan.label] })}</Notice></div>
        )}
        {rsaShortPastHorizon(plan.label, days) && <div className="field full"><Notice tone="warn">{t('cas.create.rsa2048Horizon')}</Notice></div>}
      </>
    )
  }

  const fullForm = (sentence, blocked, args, open = () => onOpenFull?.(args)) => (
    <div className="field full">
      {blocked && <Notice tone="warn" role="status">{t(`${P}${blocked}`)}</Notice>}
      <small>{t(sentence)}</small>{' '}
      <Btn icon="right" onClick={open} disabled={busy || undefined} data-action="pki-wizard-full-form">{t(`${P}openFullForm`)}</Btn>
    </div>
  )

  const summary = (ca) => ca && (
    <div className="field full" data-testid="pki-wizard-summary">
      <Notice tone="success" role="status">
        {t(`${P}created`, { name: nameOfCA(ca), key: ca.key_type || '', date: ca.valid_to ? dateOf(ca.valid_to) : '' })}
      </Notice>
    </div>
  )

  const renderRoot = () => {
    const cabf = cabfRoots(list)
    const creating = rootCreating
    const willSet = !creating && root ? POINTERS.filter((p) => rootTargets[p] && !pointerActive(root, p)) : []
    // Said, never rewritten: the root's own URLs are changed on the CRL and OCSP page
    const elsewhere = !creating && root ? pointersElsewhere(root, effective, rootTargets) : []
    return (
      <div className="form-fields">
        {rootFrozen ? summary(root) : (
          <>
            {roots.length > 0 && (
              <ChoiceField name="pki-wizard-root-mode" legend={<span className="sr-only">{t(`${P}rootMode`)}</span>} value={rootMode}
                onChange={(v) => { setRootMode(v); setError('') }} disabled={busy}
                options={[{ value: 'existing', label: t(`${P}rootExisting`) }, { value: 'new', label: t(`${P}rootNew`) }]} />
            )}
            {!creating ? (
              <Select id="pki-wizard-root" label={t(`${P}rootPick`)} full value={rootId == null ? '' : String(rootId)}
                onChange={(v) => pickRoot(v ? Number(v) : null)}
                options={[
                  ...roots.map((c) => ({ value: String(c.id), label: c.key_type ? `${nameOfCA(c)} (${c.key_type})` : nameOfCA(c) })),
                  ...cabf.map((c) => ({ value: String(c.id), label: t(`${P}cabfListed`, { name: nameOfCA(c) }), disabled: true })),
                ]} />
            ) : (
              <>
                {subjectFields('pki-wizard-root', rootForm, (patch) => setRootForm((f) => ({ ...f, ...patch })), busy)}
                <Select id="pki-wizard-root-key" label={t('common.keyAlgorithm')} value={rootPlan.label || ''} options={keyOptions(rootLimits)}
                  onChange={(v) => setRootKey(v)} disabled={busy || !rootLimits.keys.length} />
                <Select id="pki-wizard-root-years" label={t('common.validityPeriod')} value={String(rootYears)} options={yearOptions}
                  onChange={(v) => setRootYears(Number(v) || 10)} disabled={busy} />
                {warnings(rootPlan, rootYears, rootLimits)}
              </>
            )}
            {creating && fullForm(`${P}fullFormRoot`, rootPlan.blocked, { type: 'root' })}
            {cabf.length > 0 && (
              <div className="field full" data-testid="pki-wizard-cabf">
                {/* The existing-root Select lists them disabled; a creation lists them here */}
                {creating && <ul className="wizard-forms">{cabf.map((c) => <li key={c.id}>{t(`${P}cabfListed`, { name: nameOfCA(c) })}</li>)}</ul>}
                <small>{t(`${P}cabfHint`)}</small>
              </div>
            )}
            {canImport && (
              <div className="field full"><TextLink icon="upload" iconFirst onClick={onOpenImport} data-action="pki-wizard-import">{t(`${P}importCa`)}</TextLink></div>
            )}
          </>
        )}
        {pointerBoxes({ id: 'pki-wizard-root', ca: creating ? null : root, created: creating || rootFrozen, wanted: rootWanted, setWanted: setRootWanted, legend: t(`${P}pointers`) })}
        {elsewhere.length > 0 && (
          <div className="field full" data-testid="pki-wizard-root-elsewhere">
            <Notice tone="warn" role="status">
              {t(`${P}rootElsewhere`, { name: nameOfCA(root), url: primaryUrl(root, elsewhere[0]) })}{' '}
              <TextLink to={`/crl-ocsp?item=${root.id}&section=distribution`} onClick={close}>{t(`${P}rootElsewhereLink`)}</TextLink>
            </Notice>
          </div>
        )}
        {willSet.length > 0 && !rootFrozen && root && (
          <div className="field full"><Notice role="status">{t(`${P}willTurnOn`, { name: nameOfCA(root), pointers: willSet.map(pointerName).join(', ') })}</Notice></div>
        )}
      </div>
    )
  }

  const renderIssuing = () => {
    const creating = issuingCreating
    const setForm = (patch) => setIssuingForm((f) => ({ ...f, ...patch }))
    const fullArgs = { type: 'intermediate', parentId: rootId }
    return (
      <div className="form-fields">
        {issuingFrozen ? summary(issuing) : (
          <>
            {children.length > 0 && (
              <ChoiceField name="pki-wizard-issuing-mode" legend={<span className="sr-only">{t(`${P}issuingMode`)}</span>} value={issuingMode}
                onChange={(v) => { setIssuingMode(v); setError('') }} disabled={busy}
                options={[{ value: 'existing', label: t(`${P}issuingExisting`) }, { value: 'new', label: t(`${P}issuingNew`) }]} />
            )}
            {!creating ? (
              <Select id="pki-wizard-issuing" label={t(`${P}issuingPick`)} full value={issuingId == null ? '' : String(issuingId)}
                onChange={(v) => setIssuingId(v ? Number(v) : null)}
                options={children.map((c) => ({ value: String(c.id), label: c.key_type ? `${nameOfCA(c)} (${c.key_type})` : nameOfCA(c) }))} />
            ) : (
              <>
                {subjectFields('pki-wizard-issuing', issuingSubject, setForm, busy)}
                <Select id="pki-wizard-issuing-key" label={t('common.keyAlgorithm')} value={issuingPlan.label || ''} options={keyOptions(issuingLimits)}
                  onChange={(v) => setIssuingKey(v)} disabled={busy || !issuingLimits.keys.length} />
                <Select id="pki-wizard-issuing-years" label={t('common.validityPeriod')} value={String(issuingYears)} options={yearOptions}
                  onChange={(v) => setIssuingYears(Number(v) || 5)} disabled={busy} />
                {boundByRoot && <div className="field full"><small data-testid="pki-wizard-bound">{t(`${P}boundByRoot`, { date: dateOf(root.valid_to) })}</small></div>}
                {warnings(issuingPlan, issuingYears, issuingLimits)}
              </>
            )}
            {creating && fullForm(`${P}fullFormIssuing`, issuingPlan.blocked, fullArgs,
              () => run(async () => { if (root && await rootStillPublishing()) onOpenFull?.(fullArgs) }))}
          </>
        )}
        {pointerBoxes({ id: 'pki-wizard-issuing', ca: creating ? null : issuing, created: creating || issuingFrozen, wanted: issuingWanted, setWanted: setIssuingWanted, legend: t(`${P}pointersIssuing`) })}
      </div>
    )
  }

  const renderCheck = () => {
    if (!report) return <p className="muted small">{t('common.loading')}</p>
    const rows = pointerReport(report.root, report.issuing, rootTargets, { createdRoot: rootFrozen })
    const issued = POINTERS.filter((p) => pointerActive(report.issuing, p))
    const ownUrls = { cdp: report.issuing.cdp_urls, ocsp: report.issuing.ocsp_urls, aia: report.issuing.aia_ca_issuers_urls }
    const crlLine = (ca) => (
      <li key={ca.id}>
        {t(`${P}crlLine`, {
          name: nameOfCA(ca), status: t(ca.crlStatus === 'Active' ? `${P}crlPublished` : `${P}crlNone`),
          next: ca.nextCrlUpdate && ca.nextCrlUpdate !== 'N/A' ? dateOf(ca.nextCrlUpdate) : '—',
        })}
      </li>
    )
    return (
      <div className="form-fields">
        <section className="field full" data-testid="pki-wizard-in-cert">
          <h4>{t(`${P}inCert`)}</h4>
          {rows.map((row) => (
            <div key={row.pointer} className="wizard-report-row" data-testid={`pki-wizard-report-${row.pointer}`} data-state={row.state}>
              <span>{pointerName(row.pointer)}</span>{' '}
              <Pill tone={STATE_TONES[row.state]} label={t(`${P}state.${row.state}`)} />
              {row.urls.map((u) => <CommandBlock key={u} text={u} label={pointerName(row.pointer)} wrap />)}
              {row.state === 'missing' && <small>{t(`${P}missingWhy`)}</small>}
              {row.state === 'https' && <small>{t(`${P}httpsWhy`)}</small>}
            </div>
          ))}
        </section>
        <section className="field full" data-testid="pki-wizard-for-issued">
          <h4>{t(`${P}forIssued`)}</h4>
          {issued.length ? (
            <ul className="wizard-forms">
              {issued.map((p) => <li key={p}><span>{pointerName(p)}</span> <span className="wizard-url"><code>{(ownUrls[p] || []).join(' ')}</code></span></li>)}
            </ul>
          ) : <small>{t(`${P}noneActive`)}</small>}
        </section>
        <section className="field full" data-testid="pki-wizard-crl">
          <h4>{t(`${P}crl`)}</h4>
          <ul>{[report.root, report.issuing].map(crlLine)}</ul>
          {!canCrl && <small>{t(`${P}crlNoPermission`)}</small>}
          <TextLink to="/crl-ocsp" onClick={close}>{t(`${P}crlPage`)}</TextLink>
        </section>
        <section className="field full" data-testid="pki-wizard-next-steps">
          <h4>{t(`${P}nextSteps`)}</h4>
          <ul className="wizard-forms">
            <li><TextLink to="/certificates?action=create" onClick={close}>{t(`${P}issueCert`)}</TextLink></li>
            <li><TextLink to="/acme?tab=config" onClick={close}>{t(`${P}enableProtocol`)}</TextLink></li>
            <li>
              <TextLink to={`/cas?authority=${rootId}`} onClick={close}>{t(`${P}rootOffline`)}</TextLink>
              <small style={{ display: 'block' }}>
                {t(`${P}rootOfflineWhy`)}{' '}
                <TextLink to={`/crl-ocsp?item=${rootId}&section=ocsp`} onClick={close}>{t(`${P}delegatedLink`)}</TextLink>
              </small>
            </li>
          </ul>
        </section>
      </div>
    )
  }

  const lostProblem = lost && (
    <Notice tone="bad" role="alert">
      {t(`${P}rootLost`, { pointers: lost.map(pointerName).join(', ') })}{' '}
      <Btn icon="left" onClick={() => goTo(1)} data-action="pki-wizard-back-root">{t(`${P}backToRoot`)}</Btn>
    </Notice>
  )

  const bodies = [renderAddress, renderRoot, renderIssuing, renderCheck]
  const nexts = [nextAddress, nextRoot, nextIssuing]
  // What the click writes: an address, a CA, the pointers of one that exists, its missing CRL
  const changes = (ca, targets) => !!ca && Object.keys(pointerPatch(ca, targets)).length > 0
  const nextAct = [
    editing && canEditAddress && address.trim() !== stored ? 'saveAddress' : undefined,
    rootCreating ? 'createRoot' : changes(root, rootTargets) ? 'updateCa' : undefined,
    issuingCreating ? 'createIssuing' : changes(issuing, issuingTargets) ? 'updateCa' : canCrl ? 'checkCrls' : undefined,
  ][step]
  const nextDisabled = (step === 0 && endpoints != null && !effective && !canEditAddress)
    || (step === 1 && rootCreating && !!rootPlan.blocked)
    || (step === 2 && issuingCreating && !!issuingPlan.blocked)

  return (
    <WizardDialog title={t(`${P}title`)} testId="pki-setup-wizard" steps={stepLabels} step={step} progressLabel={t(`${P}progress`)}
      busy={busy} onGo={(i) => goTo(i)} onClose={close} titleId="pki-wizard-step-title" intro={t(`${P}intro${step}`)}
      carried={carried.length > 0 && carried.map((n) => <span key={n.key} style={{ display: 'block' }}>{n.text}</span>)}
      error={error} errorId="pki-wizard-error" problem={lostProblem} problemKeys={[lost]} problemTestId="pki-wizard-problem"
      onPrevious={() => goTo(step - 1)} onNext={nexts[step]} nextAct={nextAct} nextId="pki-wizard-next" nextDisabled={nextDisabled}
      onFinish={() => onFinish?.(issuingId)} finishId="pki-wizard-finish">
      {bodies[step]()}
    </WizardDialog>
  )
}

const STATUS = { ok: ['good', 'statusOk'], fail: ['bad', 'statusFail'], warn: ['warn', 'statusWarn'] }
function StatusPill({ status, t }) {
  // A check not run says so: the settings page's own skip label is an icon alone
  if (!STATUS[status]) return <Pill tone="muted" label={t(`${P}checkSkipped`)} />
  const [tone, key] = STATUS[status]
  return <Pill tone={tone} label={t(`settings.publicEndpoints.${key}`)} />
}
