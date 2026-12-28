/**
 * The dialog of an issuance (IssueCertificateForm) or of a renewal (RenewForm): it sends the reviewed request, then says what came of it in a result screen
 * (issued, renewed, or held for approval). The focus goes back to the opener when it closes.
 */
import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react'
import { useInRouterContext, useNavigate } from 'react-router'
import { useTranslation } from 'react-i18next'
import { AtelierDialog } from '../../components/atelier/AtelierDialog'
import { EmptyBlock } from '../../components/atelier/EmptyBlock'
import { Icon } from '../../components/atelier/Icon'
import { deployWizardOffered } from '../../components/deploy/deployForms'
import { certificatesService, csrsService, casService } from '../../services'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { issueWithSubjectOverride } from '../../lib/uniqueSubject'
import { noticesOf } from '../../lib/notices'
import { duplicateCertificate } from '../../lib/duplicateCertificate'
import { previousVersionState } from '../../lib/previousVersions'
import { signingCas } from '../../lib/caSelection'
import { CertificateDownload } from './dialogs/CertificateDownload'
import { IssueCertificateForm } from './IssueCertificateForm'
import { RenewForm } from './issue/RenewForm'

const DeployWizard = lazy(() => import('../../components/deploy/DeployWizard'))

const P = 'certificates.issueForm.'

function ViewApproval({ id, onDone, t }) {
  const navigate = useNavigate()
  return (
    <button type="button" className="btn primary" data-write="false" onClick={() => { onDone(); navigate(`/approvals?id=${id}`) }}>
      {t(`${P}resultViewApproval`)}
    </button>
  )
}

/** No authority can sign: the way to one instead of a form that cannot be sent. */
function NoAuthority({ limited, canCreate, onDone, t }) {
  const navigate = useNavigate()
  const to = canCreate ? { label: t('cas.pkiWizard.open'), icon: 'layers', primary: true, onClick: () => { onDone(); navigate('/cas?action=setup-pki') } } : undefined
  return <EmptyBlock id="no-authority" icon="shield" title={t(`${P}noAuthority.title`)} text={t(`${P}noAuthority.${limited ? 'limited' : canCreate ? 'text' : 'ask'}`)} action={to} />
}

/** The screen after the request went out: what happened, and what to do with the certificate. */
function Result({ result, onClose, onOpen, onDownload, onDeploy, canSeeApprovals, inRouter, t }) {
  const held = result.kind === 'approval'
  const waiting = result.kind === 'pending'
  const strong = (key, params) => {
    const marker = '\u0000'
    const [a, b] = String(t(key, { ...params, name: marker })).split(marker)
    return b === undefined ? a : <>{a}<strong>{result.name}</strong>{b}</>
  }
  return (
    <div data-testid="issue-result">
      <div className={held || waiting ? 'result-icon warn' : 'result-icon'}>
        <Icon name={held ? 'warning' : waiting ? 'clock' : 'check'} />
      </div>
      <h3 className="result-title">{t(`${P}result.${result.kind}.title`)}</h3>
      <p className="result-copy">
        {strong(`${P}result.${result.kind}.copy`, { policy: result.policy ?? '' })}
        {result.related && <> {t(result.related.key, result.related.params)}</>}
      </p>
      {result.previous && (
        <p className="result-copy" data-testid="result-previous">{t('previousVersions.result', { state: previousVersionState(result.previous, t) })}</p>
      )}
      {result.notices?.map((notice) => (
        <div className="notice warn" style={{ marginTop: 20 }} key={notice}><Icon name="warning" /><span>{notice}</span></div>
      ))}
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onClose}>{t('common.close')}</button>
        {held && result.approvalId != null && canSeeApprovals && inRouter && (
          <ViewApproval id={result.approvalId} onDone={onClose} t={t} />
        )}
        {!held && !waiting && result.certificate && onDeploy && (
          <button type="button" className="btn" data-write="false" data-action="deploy" onClick={onDeploy}><Icon name="upload" />{t(`${P}resultDeploy`)}</button>
        )}
        {!held && !waiting && result.certificate && (
          <button type="button" className="btn" data-write="false" data-action="download" onClick={onDownload}><Icon name="download" />{t('common.download')}</button>
        )}
        {!held && !waiting && result.certificate && (
          <button type="button" className="btn primary" data-write="false" data-result-open={result.certificate.id} onClick={() => onOpen(result.certificate)}>{t(`${P}resultViewCertificate`)}</button>
        )}
      </div>
    </div>
  )
}

/**
 * @param {object} p
 * @param {boolean} p.open
 * @param {(open: boolean) => void} p.onOpenChange
 * @param {'issue'|'renew'} [p.mode]
 * @param {object} [p.certificate]  the certificate a renewal starts from
 * @param {object[]} [p.cas]  the CAs to choose from; loaded here when absent
 * @param {boolean} [p.casListed]  false while the opener's `cas` is not read yet: the dialog reads its own
 * @param {object} [p.initialData]  a prefill (duplicate of a CSR or a certificate, the authority an issuance starts from)
 * @param {(issued: object|null) => void} [p.onIssued]  once a certificate was issued or renewed
 * @param {(issued: object) => void} [p.onOpen]  "View the certificate" of the result screen
 * @param {() => void} [p.onMutate]  just before a mutating request
 * @param {() => void} [p.onRevoke]  revoke instead of renewing: offered when the key may be exposed
 */
export function IssueCertificateDialog({
  open, onOpenChange, mode = 'issue', certificate = null, cas: openerCas, casListed, initialData, onIssued, onOpen, onMutate, onRevoke,
}) {
  // An opener's list not read yet is no list: a duplicate's CA judged against it would be lost
  const cas = casListed === false ? null : openerCas
  const { t } = useTranslation()
  const { showConfirm } = useNotification()
  const { hasPermission, scopeOf, canOnCa, canAny, isAdmin } = usePermission()
  // write:certificates held on some CAs only (#464): the CAs offered are those of the scope
  const issueScope = typeof scopeOf === 'function' ? scopeOf('write:certificates') : null
  // Limited, or without read:cas: the CAs offered are those the server lists for write:certificates
  const limited = mode !== 'renew' && typeof scopeOf === 'function'
    && ((Array.isArray(issueScope) && issueScope.length > 0) || (issueScope === null && !hasPermission('read:cas')))
  const [scopedCas, setScopedCas] = useState(null)
  const inRouter = useInRouterContext()
  const [step, setStep] = useState(1)
  const [result, setResult] = useState(null)
  // What the result screen opens above itself: 'download' or 'deploy'
  const [next, setNext] = useState(null)
  const [deployResume, setDeployResume] = useState({})
  // While the request is out the dialog stays: its answer always reaches the result screen
  const sendingRef = useRef(false)
  const [loadedCas, setLoadedCas] = useState([])
  const [casRead, setCasRead] = useState(false)
  // A list that could not be read says nothing about the authorities
  const [casFailed, setCasFailed] = useState(false)
  // One upload per CSR text: a retry after a refused signature signs the request already uploaded
  const [uploaded, setUploaded] = useState({ pem: null, id: null })
  const renew = mode === 'renew'
  // The dialog's own close button (the mockup's « Fermer la fenêtre »)
  const closeButton = () => document.querySelector('[data-testid="issue-dialog"] .modal-head [data-action="close-modal"]')

  useEffect(() => {
    if (!open || !limited) return undefined
    let cancelled = false
    casService.getAll({ for: 'write:certificates' })
      .then((res) => { if (!cancelled) setScopedCas(res?.data || []) }, () => { if (!cancelled) { setScopedCas([]); setCasFailed(true) } })
    return () => { cancelled = true }
  }, [open, limited])
  const offeredCas = limited ? (scopedCas || []).filter((ca) => canOnCa('write:certificates', ca.id)) : (cas || loadedCas)
  // Whether the CAs offered are known yet: a duplicate's CA is judged against them only then
  const casLoaded = limited ? scopedCas !== null : (!!cas || casRead)
  // A file read for « Prefill from a file » (#474) replaces the prefill; the form starts over from it
  const [fromFile, setFromFile] = useState(null)
  const prefill = fromFile?.initialData || initialData
  const duplicate = !renew && prefill?.duplicate ? prefill.duplicate : null
  useEffect(() => {
    if (!open || cas || limited) return undefined
    let cancelled = false
    // A renewal reads them only to name the issuer's level: a failure leaves its name alone
    Promise.resolve().then(() => casService.getAll())
      .then((res) => { if (!cancelled) setLoadedCas(res?.data || []) }).catch(() => { if (!cancelled) setCasFailed(true) })
      .finally(() => { if (!cancelled) setCasRead(true) })
    return () => { cancelled = true }
  }, [open, cas, limited])
  useEffect(() => { if (!open) { setStep(1); setResult(null); setFromFile(null); setNext(null); setDeployResume({}) } }, [open])
  const prefillFile = useCallback((detail, file) => {
    setFromFile((prev) => ({ initialData: duplicateCertificate(detail, { file }).initialData, n: (prev?.n || 0) + 1 }))
  }, [])

  const close = () => onOpenChange(false)
  // Escape and the close button both go through here: neither closes while the request is out
  const changeOpen = (next) => { if (next || !sendingRef.current) onOpenChange(next) }
  const busy = (on) => { sendingRef.current = on }

  const submit = useCallback(async (body, { kind = renew ? 'renew' : 'issue', csr } = {}) => {
    onMutate?.()
    const name = certificate?.cn || certificate?.common_name || body.cn || ''
    if (kind === 'renew') {
      const res = await certificatesService.renew(certificate.id, body)
      if (res?.data?.approval_required) {
        return { result: { kind: 'approval', name, policy: res.data.policy_name ?? '', approvalId: res.data.approval_id } }
      }
      onIssued?.(res?.data || null)
      if (res?.meta?.msca_status === 'pending') return { result: { kind: 'pending', name } }
      const related = res?.data?.related_renewed
      return {
        result: {
          kind: 'renewed', name, certificate: res?.data?.id ? res.data : certificate, notices: noticesOf(res), previous: res?.data?.previous_version,
          related: related?.length ? { key: 'certificates.hybrid.renewedWithRelated', params: { id: related.join(', #') } } : null,
        },
      }
    }
    let response
    if (kind === 'csr') {
      let csrId = uploaded.pem === csr ? uploaded.id : null
      if (!csrId) {
        const res = await csrsService.upload(csr)
        csrId = res?.data?.id
        setUploaded({ pem: csr, id: csrId })
      }
      const { ca_id, validity_days, validity_seconds, cert_type, extra_ekus = [], ...rest } = body
      // A duration under a day, or between whole days, is signed in seconds (#477)
      const validity = validity_seconds ? { validity_seconds } : validity_days
      response = await issueWithSubjectOverride(
        (options) => csrsService.sign(csrId, ca_id, validity, cert_type, extra_ekus, {}, { ...rest, ...options }),
        showConfirm, t)
    } else {
      response = await issueWithSubjectOverride(
        (options) => certificatesService.create({ ...body, ...options }), showConfirm, t)
    }
    if (response === null) return { cancelled: true }  // the operator kept the refusal of a taken subject
    if (response?.data?.approval_required) {
      return { result: { kind: 'approval', name, policy: response.data.policy_name ?? '', approvalId: response.data.approval_id } }
    }
    // A hybrid pair answers { certificate: classical, related: ML-DSA }
    const pair = response?.data?.certificate ? response.data : null
    const issued = pair ? pair.certificate : response?.data
    onIssued?.(issued?.id ? issued : null)
    return {
      result: {
        kind: 'issued', name: issued?.cn || issued?.common_name || name, certificate: issued?.id ? issued : null,
        notices: noticesOf(response),
        related: pair ? { key: 'certificates.hybrid.pairIssued', params: { classical: pair.certificate.id, pq: pair.related?.id } } : null,
      },
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [renew, certificate, uploaded, onIssued, onMutate, t])

  const sent = useCallback((outcome) => {
    if (!outcome?.result) return
    setResult(outcome.result)
    // The result screen replaces the form: its close button takes the focus, as in the Atelier
    setTimeout(() => closeButton()?.focus())
  }, [])

  const noAuthority = !renew && casLoaded && !casFailed && signingCas(offeredCas).length === 0
  const title = result ? t(`${P}result.${result.kind}.head`)
    : step === 2 ? t(`${P}titleReview`) : renew ? t(`${P}titleRenew`, { name: certificate?.cn || certificate?.common_name || '' }) : t(duplicate && !duplicate.file ? `${P}titleDuplicate` : `${P}titleIssue`)
  const subtitle = duplicate?.file ? t(`${P}subtitleFromFile`, { file: duplicate.file })
    : duplicate ? t(`${P}subtitleDuplicate`, { name: duplicate.name })
    : t(`${P}subtitleIssue`)
  if (!open) return null
  const issued = result?.certificate
  const send = async (...args) => { busy(true); try { return await submit(...args) } finally { busy(false) } }
  return (
    <>
      <AtelierDialog title={title} subtitle={step === 1 && !result && !renew && !noAuthority ? subtitle : undefined}
        size={result || noAuthority ? 'narrow' : renew ? '' : 'wide'} onClose={() => changeOpen(false)} testId="issue-dialog">
        {result && (
          <Result result={result} t={t} inRouter={inRouter} canSeeApprovals={hasPermission('read:approvals')}
            onClose={close} onOpen={(shown) => { close(); onOpen?.(shown) }} onDownload={() => setNext('download')}
            onDeploy={hasPermission('write:deploy') && deployWizardOffered(issued) ? () => setNext('deploy') : undefined} />
        )}
        {!result && renew && <RenewForm certificate={certificate} cas={offeredCas} onSubmit={send} onSent={sent} onCancel={close} onRevoke={onRevoke} t={t} />}
        {!result && noAuthority && inRouter && <NoAuthority limited={limited} canCreate={hasPermission('write:cas')} onDone={close} t={t} />}
        {!result && !renew && !(noAuthority && inRouter) && (
          <IssueCertificateForm
            key={fromFile?.n || 0}
            cas={offeredCas}
            initialData={prefill}
            onPrefillFile={prefillFile}
            casLoaded={casLoaded}
            administrator={isAdmin?.() === true}
            canUseCsr={canAny ? canAny('write:csrs') : hasPermission('write:csrs')}
            onSubmit={send}
            onSent={sent}
            onCancel={close}
            onStepChange={setStep}
            reviewFocus={closeButton}
            t={t}
          />
        )}
      </AtelierDialog>
      {next === 'download' && issued && <CertificateDownload certificate={issued} cas={offeredCas} onClose={() => setNext(null)} />}
      {next === 'deploy' && issued && (
        <Suspense fallback={null}>
          <DeployWizard certificate={issued} resume={deployResume} onResume={(patch) => setDeployResume((r) => ({ ...r, ...patch }))}
            onClose={() => setNext(null)} onFinish={() => { setDeployResume({}); setNext(null) }} />
        </Suspense>
      )}
    </>
  )
}
