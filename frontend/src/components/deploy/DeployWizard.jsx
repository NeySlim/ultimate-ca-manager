/**
 * A certificate deployed on a server in one dialog of four steps (target, access, files, first
 * delivery and renewal). Each step saves what it makes when Suivant is pressed, with the routes the
 * other views use, so closing keeps it and a reopening picks it up (`resume`, held by the caller).
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { WizardDialog, useWizardRun } from '../atelier/WizardDialog'
import { TestVerdict } from '../atelier/TestVerdict'
import { CommandBlock } from '../atelier/CommandBlock'
import { Btn, TextLink } from '../atelier/Btn'
import { ChoiceField, Notice, Select } from '../atelier/Form'
import CertificatePickerModal from '../CertificatePickerModal'
import { DeployTargetFields } from './DeployTargetFields'
import { DeployBindingFields } from './DeployBindingFields'
import { EMPTY_BINDING_FORM, EMPTY_TARGET_FORM, bindingForm, bindingPayload, changedBindingFields, targetPayload } from './deployForms'
import { authorizeKeyCommand } from './deploySnippets'
import { certificatesService, deployService, settingsService } from '../../services'
import { isConnectionTestFailure, testFailureReason } from '../../services/connectionTest'
import { usePermission } from '../../hooks'
import { chainGapText } from '../../lib/chainGap'
import { autoRenewalCoverage } from '../../lib/autoRenewalCoverage'
import { MAX_OLD_DAYS, oldChoiceBody, oldChoiceOf, oldDaysValid } from '../../lib/previousVersions'
import { OldCertificateChoice } from '../../pages/certificates/previous/OldCertificateChoice'
import { fetchChainVariants } from '../../lib/crossCertificates'
import { useFipsMode } from '../../lib/policyAlgorithms'
import { serverMs } from '../../lib/serverTime'
import { formatDate } from '../../lib/utils'

const P = 'deploy.wizard.'
const LAST = 3
// The first delivery is read again every 3 s while it waits in the queue, two minutes at most
export const POLL_MS = 3000
export const POLL_LIMIT_MS = 120000
// A verdict past which Continuer quand même would only fail again: no way past it here
const BLOCKING_REASONS = ['host_key_mismatch', 'secret_unreadable']

const sameId = (a, b) => a != null && b != null && Number(a) === Number(b)
const dataOf = (res) => res?.data ?? res
const byId = (list) => [...new Map(list.map((item) => [Number(item.id), item])).values()]
const nameOf = (cert, t) => cert?.cn || cert?.common_name || cert?.descr || cert?.name || (cert ? `${t('common.certificate')} #${cert.id}` : '')

function retryIn(at, now = Date.now()) {
  const ms = serverMs(at) - now
  if (!Number.isFinite(ms)) return ''
  const seconds = Math.max(0, Math.ceil(ms / 1000))
  const minutes = Math.floor(seconds / 60)
  return minutes > 0 ? `${minutes}m ${String(seconds % 60).padStart(2, '0')}s` : `${seconds}s`
}

export default function DeployWizard({ certificate = null, resume = {}, onResume, onClose, onFinish }) {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const fips = useFipsMode()
  const { busy, error, setError, run, requestClose } = useWizardRun()

  const [ready, setReady] = useState(false)
  const [step, setStep] = useState(0)
  const [carried, setCarried] = useState(null)

  // Step 1: the target. What the wizard creates joins this list until the caller reads it again
  const [targets, setTargets] = useState([])
  const [bound, setBound] = useState([])
  const [mode, setMode] = useState('existing')
  const [targetId, setTargetId] = useState(null)
  const [targetDraft, setTargetDraft] = useState(EMPTY_TARGET_FORM)
  const [createdTargetId, setCreatedTargetId] = useState(null)

  // Step 2: the test
  const [verdict, setVerdict] = useState(null)
  const [continued, setContinued] = useState(false)

  // Step 3: the certificate and its deployment on the target
  const [cert, setCert] = useState(certificate)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [binding, setBinding] = useState(null)
  const [bindingNote, setBindingNote] = useState(null)
  const [checkedPair, setCheckedPair] = useState(null)
  const [form, setForm] = useState(EMPTY_BINDING_FORM)
  const [chainVariants, setChainVariants] = useState([])
  const [queuedNone, setQueuedNone] = useState(false)

  // Step 4: the first delivery and the renewal
  const [deliveries, setDeliveries] = useState(null)
  const [stalled, setStalled] = useState(false)
  const [readKey, setReadKey] = useState(0)
  const [pinnedAtDelivery, setPinnedAtDelivery] = useState(null)
  const [renewal, setRenewal] = useState(null)
  const [enableRenewal, setEnableRenewal] = useState(false)
  const [old, setOld] = useState(null)

  const target = targets.find((x) => sameId(x.id, targetId)) || null
  const isHttp = target?.kind === 'http'
  const pair = cert && target ? `${cert.id}:${target.id}` : null

  // ── Opening: the targets, this certificate's deployments, then the step kept or the likeliest target ──
  useEffect(() => {
    let off = false
    ;(async () => {
      let list = []
      let mine = []
      let held = certificate
      try {
        list = dataOf(await deployService.getTargets()) || []
        if (!held && resume.certificateId) {
          held = await certificatesService.getById(resume.certificateId).then(dataOf).catch(() => null)
        }
        if (held) mine = dataOf(await deployService.getBindings({ certificate_id: held.id }).catch(() => ({ data: [] }))) || []
      } catch (e) {
        if (!off) setError(e?.message || t(`${P}loadFailed`))
      }
      if (off) return
      const usable = list.filter((x) => x.enabled)
      const kept = usable.find((x) => sameId(x.id, resume.targetId))
      const behind = usable.find((x) => mine.some((b) => sameId(b.target_id, x.id) && b.last_delivery?.status !== 'delivered'))
      const chosen = kept || behind || usable[0] || null
      let s = Math.min(Math.max(Number(resume.step) || 0, 0), LAST)
      if (!kept) s = 0
      const keptBinding = kept && held ? mine.find((b) => sameId(b.id, resume.bindingId) && sameId(b.target_id, kept.id)) : null
      if (s >= LAST && !keptBinding) s = 2
      setTargets(byId(list))
      setBound(mine)
      setCert(held)
      setTargetId(chosen?.id ?? null)
      setMode(usable.length ? 'existing' : 'new')
      if (keptBinding && s === LAST) {
        setBinding(keptBinding)
        setForm(bindingForm(keptBinding))
        setCheckedPair(`${held.id}:${kept.id}`)
      }
      setStep(s)
      setReady(true)
    })()
    return () => { off = true }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const goTo = (next, note = null) => {
    setError('')
    setCarried(note)
    setVerdict(null)
    setStep(next)
    onResume?.({ step: next })
  }

  const close = () => requestClose(onClose)

  // A change of target or of mode forgets what was found for the previous one
  const forgetTarget = () => {
    setVerdict(null)
    setContinued(false)
    setBinding(null)
    setBindingNote(null)
    setCheckedPair(null)
    setDeliveries(null)
    setPinnedAtDelivery(null)
    setQueuedNone(false)
    setError('')
    askedPin.current = null
  }
  const chooseMode = (next) => { setMode(next); forgetTarget() }
  const chooseTarget = (id) => {
    setTargetId(id ? Number(id) : null)
    forgetTarget()
    onResume?.({ targetId: id ? Number(id) : null, bindingId: null })
  }

  // ── Step 1 ──
  const nextTarget = () => run(async () => {
    if (mode === 'new') {
      const body = targetPayload(targetDraft, { editing: Boolean(createdTargetId) })
      let saved
      if (createdTargetId) {
        // Back here after the creation: the same target, every value sent again (its key only if typed)
        saved = dataOf(await deployService.updateTarget(createdTargetId, body))
      } else {
        saved = dataOf(await deployService.createTarget(body))
        setCreatedTargetId(saved.id)
      }
      const id = saved?.id ?? createdTargetId
      setTargets((list) => byId([...list.filter((x) => !sameId(x.id, id)), { ...(list.find((x) => sameId(x.id, id)) || {}), ...saved, id }]))
      if (!sameId(id, targetId)) forgetTarget()
      setTargetId(id)
      onResume?.({ targetId: id })
      goTo(1)
      return
    }
    if (!target) { setError(t(`${P}targetRequired`)); return }
    onResume?.({ targetId: target.id })
    goTo(1)
  })

  // ── Step 2 ──
  const passTest = () => { setContinued(true); goTo(2) }
  const nextAccess = () => run(async () => {
    setVerdict(null)
    if (!target) { setError(t(`${P}targetRequired`)); return }
    let result
    try {
      result = dataOf(await deployService.testTarget(target.id))
    } catch (e) {
      if (!isConnectionTestFailure(e)) throw e
      const reason = testFailureReason(e)
      if (reason === 'host_key_mismatch') { setError(`${e.message} ${t(`${P}hostKeyReset`, { name: target.name })}`); return }
      if (BLOCKING_REASONS.includes(reason)) { setError(e.message); return }
      setVerdict({ reason, message: e.message })
      return
    }
    setContinued(false)
    if (result?.host_key_fingerprint) {
      setTargets((list) => list.map((x) => (sameId(x.id, target.id) ? { ...x, host_key_fingerprint: result.host_key_fingerprint, host_key_pinned: true } : x)))
    }
    const note = isHttp
      ? t(`${P}testOkHttp`, { status: result?.status_code ?? '?' })
      : [t(`${P}testOkSsh`, { fingerprint: result?.host_key_fingerprint || '?' }), result?.host_key_pinned_now ? t(`${P}compareFingerprint`) : null].filter(Boolean).join(' ')
    goTo(2, note)
  })

  // ── Step 3 ──
  useEffect(() => {
    setChainVariants([])
    if (cert?.id) fetchChainVariants({ type: 'certificate', id: cert.id }).then(setChainVariants)
  }, [cert?.id])

  // The deployment of this certificate on this target, read before its fields show
  useEffect(() => {
    if (step !== 2 || !pair || pair === checkedPair) return undefined
    let off = false
    deployService.getBindings({ certificate_id: cert.id, target_id: target.id })
      .then((res) => {
        if (off) return
        const found = (dataOf(res) || []).find((b) => sameId(b.target_id, target.id) && sameId(b.certificate_id ?? cert.id, cert.id))
        setBinding(found || null)
        setForm(found ? bindingForm(found) : EMPTY_BINDING_FORM)
        setBindingNote(found ? 'exists' : null)
        setCheckedPair(pair)
        if (found) onResume?.({ bindingId: found.id })
      })
      .catch((e) => { if (!off) setError(e?.message || t(`${P}loadFailed`)) })
    return () => { off = true }
  }, [step, pair, checkedPair]) // eslint-disable-line react-hooks/exhaustive-deps

  const pickCertificate = (picked) => {
    if (sameId(picked?.id, cert?.id)) return
    setCert(picked)
    setBinding(null)
    setBindingNote(null)
    setCheckedPair(null)
    setDeliveries(null)
    setQueuedNone(false)
    setError('')
    onResume?.({ certificateId: picked?.id ?? null, bindingId: null })
  }

  const nextFiles = () => run(async () => {
    if (!cert) { setError(t(`${P}certificateRequired`)); return }
    if (binding) {
      const changed = changedBindingFields(bindingPayload(form, { httpTarget: isHttp, editing: binding }), binding)
      // This PATCH delivers at once: nothing changed, nothing sent
      if (Object.keys(changed).length) {
        const updated = await deployService.updateBinding(binding.id, changed)
        setBinding((b) => ({ ...b, ...dataOf(updated) }))
        setQueuedNone(/no deployment queued/i.test(updated?.message || ''))
      }
      setDeliveries(null)
      goTo(3)
      return
    }
    let created
    try {
      created = await deployService.createBinding({ ...bindingPayload(form, { httpTarget: isHttp }), certificate_id: cert.id, target_id: target.id })
    } catch (e) {
      if (e?.status !== 409) throw e
      // Created meanwhile (another tab): the same deployment, now changed, what was typed kept
      const found = (dataOf(await deployService.getBindings({ certificate_id: cert.id, target_id: target.id })) || [])
        .find((b) => sameId(b.target_id, target.id))
      if (!found) throw e
      setBinding(found)
      setBindingNote('raced')
      onResume?.({ bindingId: found.id })
      return
    }
    const saved = dataOf(created)
    setBinding(saved)
    setBound((list) => byId([...list, saved]))
    setQueuedNone(/no deployment queued/i.test(created?.message || ''))
    setDeliveries(null)
    onResume?.({ bindingId: saved.id })
    goTo(3)
  })

  // ── Step 4 ──
  useEffect(() => {
    if (step !== LAST || !binding?.id) return undefined
    let stopped = false
    let timer = null
    const started = Date.now()
    setStalled(false)
    const read = async () => {
      let list
      try {
        list = dataOf(await deployService.getDeliveries({ binding_id: binding.id, binding_type: 'certificate', limit: 5 })) || []
      } catch (e) {
        if (!stopped) setError(e?.message || t(`${P}loadFailed`))
        return
      }
      if (stopped) return
      setDeliveries(list)
      const last = list[0]
      if (last?.status === 'pending' && !last.last_error) {
        if (Date.now() - started >= POLL_LIMIT_MS) { setStalled(true); return }
        timer = setTimeout(read, POLL_MS)
      }
    }
    read()
    return () => { stopped = true; clearTimeout(timer) }
  }, [step, binding?.id, readKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const last = deliveries?.[0] || null

  // Past a failed test, the host key was pinned by the first delivery: read it from the target then,
  // once per target (the ref holds the id of the target already read)
  const askedPin = useRef(null)
  useEffect(() => {
    if (step !== LAST || !continued || isHttp || last?.status !== 'delivered' || !target || sameId(askedPin.current, target.id)) return
    askedPin.current = target.id
    deployService.getTarget(target.id).then((res) => setPinnedAtDelivery(dataOf(res)?.host_key_fingerprint || null)).catch(() => {})
  }, [step, continued, isHttp, last?.status, target?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  // The renewal state is read on arrival, never a copy the page holds
  useEffect(() => {
    if (step !== LAST) return undefined
    let off = false
    setRenewal(null)
    setEnableRenewal(false)
    settingsService.getAutoRenewalSettings()
      .then((res) => { if (!off) { setRenewal({ settings: dataOf(res) || {} }); setOld(oldChoiceOf(dataOf(res))) } })
      .catch((e) => { if (!off) setRenewal({ settings: null, message: e?.message || '' }) })
    return () => { off = true }
  }, [step])

  const deployNow = () => run(async () => {
    try {
      const done = dataOf(await deployService.deployNow(binding.id))
      if (done) setDeliveries((list) => byId([done, ...(list || [])]).sort((a, b) => Number(b.id) - Number(a.id)))
    } catch (e) {
      if (e?.status !== 502) throw e
      setError(t(`${P}deliveryFailed`, { message: e.message }))
    }
    setStalled(false)
    setReadKey((k) => k + 1)
  })

  const coverage = renewal ? autoRenewalCoverage(cert, renewal.settings) : null
  const offerRenewal = coverage?.reason === 'disabled' && hasPermission('write:settings')

  const oldInvalid = old?.policy === 'after_days' && !oldDaysValid(old.days)
  const finish = () => (offerRenewal && enableRenewal && oldInvalid ? undefined : run(async () => {
    if (offerRenewal && enableRenewal) {
      // Global settings: only `enabled`, and the fate of the old certificates when changed here, are sent
      const stored = oldChoiceOf(renewal.settings)
      const changed = old && (old.policy !== stored.policy || (old.policy === 'after_days' && Number(old.days) !== stored.days))
      await settingsService.updateAutoRenewalSettings({ enabled: true, ...(changed && oldChoiceBody(old)) })
    }
    onFinish?.()
  }))

  // ── Bodies ──
  const targetLabel = (x) => {
    const base = `${x.name} (${x.kind === 'http' ? `${x.http_method} ${x.url}` : `${x.username}@${x.host}`})`
    if (!x.enabled) return `${base} · ${t(`${P}targetDisabled`)}`
    return bound.some((b) => sameId(b.target_id, x.id)) ? `${base} · ${t(`${P}targetBound`)}` : base
  }

  const renderTarget = () => (
    <div className="form-fields">
      {targets.length > 0 && (
        // The step's title already says « Cible »: the choice keeps its name for assistive technology only
        <ChoiceField name="deploy-wizard-mode" legend={<span className="sr-only">{t(`${P}mode`)}</span>} value={mode} onChange={chooseMode} disabled={busy}
          options={[{ value: 'existing', label: t(`${P}modeExisting`) }, { value: 'new', label: t(`${P}modeNew`) }]} />
      )}
      {mode === 'existing' ? (
        <Select id="deploy-wizard-target" label={t('deploy.target')} full value={targetId == null ? '' : String(targetId)} onChange={chooseTarget}
          placeholder={t('deploy.selectTarget')}
          options={targets.map((x) => ({ value: String(x.id), label: targetLabel(x), disabled: !x.enabled }))} />
      ) : (
        <DeployTargetFields form={targetDraft} setForm={setTargetDraft} lockKind={Boolean(createdTargetId)} fips={fips}
          idPrefix="deploy-wizard" autoFocus={false} />
      )}
    </div>
  )

  const renderAccess = () => {
    if (!target) return null
    if (isHttp) return <p className="small muted" data-testid="deploy-wizard-test-scope">{t(`${P}testScopeHttp`)}</p>
    const command = authorizeKeyCommand(target.public_key)
    return (
      <div className="form-fields">
        <div className="field full">
          <span>{t(`${P}publicKey`)}</span>
          {target.public_key
            ? <CommandBlock text={target.public_key} label={t(`${P}publicKey`)} wrap testId="deploy-wizard-public-key" />
            : <Notice tone="warn">{t('deploy.publicKeyUnavailable')}</Notice>}
        </div>
        {command && (
          <div className="field full">
            <span>{t(`${P}authorizeCommand`, { username: target.username })}</span>
            <CommandBlock text={command} label={t(`${P}authorizeCommandLabel`)} wrap testId="deploy-wizard-authorize-command" />
          </div>
        )}
        <p className="field full small muted" data-testid="deploy-wizard-test-scope">{t(`${P}testScopeSsh`)}</p>
      </div>
    )
  }

  const renderFiles = () => (
    <>
      <div className="form-fields">
        {!certificate && (
          <div className="field full" data-testid="deploy-wizard-certificate">
            <span id="deploy-wizard-certificate-label">{t('common.certificate')}</span>
            <div className="actions">
              <span className={cert ? undefined : 'muted'} aria-labelledby="deploy-wizard-certificate-label">{cert ? nameOf(cert, t) : t(`${P}noCertificate`)}</span>
              <Btn icon="search" id="deploy-wizard-pick" onClick={() => setPickerOpen(true)} disabled={busy || undefined}>{t(`${P}chooseCertificate`)}</Btn>
            </div>
          </div>
        )}
        {bindingNote && (
          <div className="field full"><Notice role="status">{t(bindingNote === 'raced' ? `${P}bindingRaced` : `${P}bindingExists`)}</Notice></div>
        )}
        {binding?.enabled === false && (
          <div className="field full"><Notice tone="warn" role="status">{t(`${P}bindingDisabled`)}</Notice></div>
        )}
      </div>
      {cert && pair && checkedPair === pair && (
        <>
          <DeployBindingFields form={form} setForm={setForm} httpTarget={isHttp} allowPrivateKey={Boolean(target.allow_private_key)}
            hasPrivateKey={Boolean(cert.has_private_key)} chainVariants={chainVariants} idPrefix="deploy-wizard" />
          {!isHttp && <p className="small muted">{t(`${P}foldersHint`)}</p>}
        </>
      )}
    </>
  )

  const deliveryBlock = () => {
    if (deliveries === null) return <p className="small muted" role="status">{t('common.loading')}</p>
    const offerDeploy = !last || last.status === 'failed' || (last.status === 'pending' && (last.last_error || stalled))
    const detail = last?.detail || {}
    return (
      <div className="settings-stack" data-testid="deploy-wizard-delivery">
        {(!last || queuedNone) && <Notice tone="warn" role="status">{t(queuedNone ? `${P}noneQueued` : `${P}noDelivery`)}</Notice>}
        {last?.status === 'pending' && !last.last_error && (
          <Notice tone={stalled ? 'warn' : undefined} role="status">{t(stalled ? `${P}stalled` : `${P}waiting`)}</Notice>
        )}
        {/* Nothing was queued by this save: the delivery before it is not shown as its outcome */}
        {last?.status === 'delivered' && !queuedNone && (
          <Notice tone="success" role="status">
            <span style={{ display: 'block' }}>{t(`${P}delivered`, { date: formatDate(last.delivered_at, { time: true }) })}</span>
            {Array.isArray(detail.pushed) && detail.pushed.length > 0 && (
              <span style={{ display: 'block', overflowWrap: 'anywhere' }} className="mono">{detail.pushed.join(' · ')}</span>
            )}
            {detail.status != null && <span style={{ display: 'block' }}>{t(`${P}httpStatus`, { status: detail.status })}</span>}
            {detail.reload_exit != null && <span style={{ display: 'block' }}>{t(`${P}reloadExit`, { code: detail.reload_exit })}</span>}
          </Notice>
        )}
        {last?.status === 'delivered' && !queuedNone && detail.chain_incomplete && (
          <Notice tone={detail.chain_incomplete.position === 'direct' ? 'warn' : undefined} role="status">
            <span title={detail.chain_incomplete.missing_issuer}>{chainGapText(detail.chain_incomplete, t)}</span>
          </Notice>
        )}
        {last?.status === 'delivered' && !queuedNone && pinnedAtDelivery && (
          <Notice tone="warn" role="status">{t(`${P}pinnedAtDelivery`, { fingerprint: pinnedAtDelivery })}</Notice>
        )}
        {last && last.status !== 'delivered' && last.last_error && (
          <Notice tone="bad" role="status">
            <span style={{ display: 'block', overflowWrap: 'anywhere' }}>{t(`${P}deliveryFailed`, { message: last.last_error })}</span>
            {last.status === 'pending' && last.next_attempt_at && (
              <span style={{ display: 'block' }}>{t('deploy.nextRetry', { date: formatDate(last.next_attempt_at, { time: true }), countdown: retryIn(last.next_attempt_at) })}</span>
            )}
            {last.status === 'failed' && <span style={{ display: 'block' }}>{t(`${P}noMoreRetry`)}</span>}
            {detail.reload_stderr && <span style={{ display: 'block', overflowWrap: 'anywhere' }} className="mono">{detail.reload_stderr}</span>}
          </Notice>
        )}
        {offerDeploy && (
          <div className="actions">
            <Btn icon="send" write id="deploy-wizard-deploy-now" onClick={deployNow} disabled={busy || undefined} aria-busy={busy || undefined}>{t('deploy.deployNow')}</Btn>
          </div>
        )}
      </div>
    )
  }

  const renewalText = () => {
    if (!coverage) return null
    const c = coverage
    const date = (d) => (d ? formatDate(d.toISOString()) : '-')
    switch (c.reason) {
      case 'covered': return c.due
        ? t(`${P}coverage.coveredDue`, { target: target?.name || '' })
        : t(`${P}coverage.covered`, { date: date(c.renewFrom), target: target?.name || '' })
      case 'disabled': return t(`${P}coverage.disabled`, { date: date(c.expires) })
      case 'source_excluded': return t(c.enabled ? `${P}coverage.source_excluded` : `${P}coverage.source_excluded_disabled`, { source: c.source })
      case 'too_short': return t(`${P}coverage.too_short`, { hours: Math.round((renewal.settings?.min_lifetime_seconds ?? 129600) / 3600) })
      // The key closes the sentence: the server's own final period is dropped
      case 'unknown': return t(`${P}coverage.unknown`, { message: (renewal.message || '').replace(/[.。]\s*$/, '') })
      default: return t(`${P}coverage.${c.reason}`)
    }
  }

  const renewalBlock = () => (
    <div className="settings-stack" data-testid="deploy-wizard-renewal" data-reason={coverage?.reason}>
      {!coverage ? <p className="small muted" role="status">{t('common.loading')}</p> : (
        <p>
          {renewalText()}
          {coverage.reason === 'source_excluded' && (
            <>{' '}<TextLink to="/deployment?tab=renewal" onClick={close}>{t(`${P}renewalSettings`)}</TextLink></>
          )}
        </p>
      )}
      {offerRenewal && (
        <div className="field full">
          <label className="checkbox-line">
            <input type="checkbox" id="deploy-wizard-enable-renewal" checked={enableRenewal} disabled={busy}
              aria-describedby="deploy-wizard-enable-renewal-hint" onChange={(e) => setEnableRenewal(e.target.checked)} />
            {t(`${P}enableRenewal`)}
          </label>
          <small id="deploy-wizard-enable-renewal-hint">{t(`${P}enableRenewalHint`)}</small>
        </div>
      )}
      {offerRenewal && enableRenewal && old && (
        <OldCertificateChoice id="deploy-wizard-old" value={old} onChange={setOld} disabled={busy} t={t}
          error={oldInvalid ? t('previousVersions.choice.daysInvalid', { max: MAX_OLD_DAYS }) : ''} />
      )}
    </div>
  )

  const renderSend = () => (
    <>
      <h4 className="section-title">{t(`${P}firstDelivery`)}</h4>
      {deliveryBlock()}
      <h4 className="section-title" style={{ marginTop: 18 }}>{t(`${P}renewal`)}</h4>
      {renewalBlock()}
    </>
  )

  const verdictBody = verdict && step === 1 && (
    <TestVerdict message={verdict.message} busy={busy} onFix={() => setVerdict(null)} onContinue={passTest}>
      {verdict.reason === 'auth' && <span style={{ display: 'block' }}>{t(`${P}authHint`, { username: target?.username || '' })}</span>}
    </TestVerdict>
  )

  const stepLabels = [t(`${P}stepTarget`), t(`${P}stepAccess`), t(`${P}stepFiles`), t(`${P}stepSend`)]
  const intro = step === 1 && target && !isHttp
    ? t(`${P}intro1`, { username: target.username, host: target.host })
    : t(`${P}intro${step}${step === 1 && isHttp ? 'Http' : ''}`)
  const bodies = [renderTarget, renderAccess, renderFiles, renderSend]
  const nexts = [nextTarget, nextAccess, nextFiles]
  const filesPending = step === 2 && pair && checkedPair !== pair
  const changed = step === 2 && binding && Object.keys(changedBindingFields(bindingPayload(form, { httpTarget: isHttp, editing: binding }), binding)).length > 0
  const nextAct = [
    mode === 'new' ? (createdTargetId ? 'saveTarget' : 'createTarget') : undefined,
    'test',
    !binding ? 'queue' : changed ? 'saveDeliver' : undefined,
  ][step]
  // A delivery still waiting, or failed, is not a finished deployment
  const finishAct = offerRenewal && enableRenewal ? 'enableRenewal'
    : queuedNone || last?.status === 'delivered' ? undefined
      : last?.status === 'failed' || last?.last_error ? 'closeFailed' : 'closeWaiting'

  return (
    <>
      <WizardDialog title={t(`${P}title`)} subtitle={certificate ? nameOf(certificate, t) : undefined} testId="deploy-wizard"
        steps={stepLabels} step={step} progressLabel={t(`${P}progress`)} busy={busy}
        onGo={(i) => goTo(i)} onClose={close} titleId="deploy-wizard-step-title" intro={ready ? intro : undefined}
        carried={carried} carriedTone="success" error={error} errorId="deploy-wizard-error"
        problem={verdictBody} problemKeys={[verdict]} problemTestId="deploy-wizard-problem"
        onPrevious={() => goTo(step - 1)} onNext={nexts[step]} nextAct={nextAct} nextId="deploy-wizard-next" nextDisabled={!ready || Boolean(filesPending)}
        onFinish={finish} finishId="deploy-wizard-finish" finishAct={finishAct} finishWrite={offerRenewal && enableRenewal}>
        {ready ? bodies[step]() : <p className="small muted" role="status">{t('common.loading')}</p>}
      </WizardDialog>
      <CertificatePickerModal isOpen={pickerOpen} onClose={() => setPickerOpen(false)} onSelect={pickCertificate}
        filters={{ status: ['valid', 'expiring'] }} />
    </>
  )
}
