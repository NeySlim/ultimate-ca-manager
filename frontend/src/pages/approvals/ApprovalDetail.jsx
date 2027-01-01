/**
 * An approval request in the module's dock: the mockup's moduleInspector() for approvals, its
 * one open tab, the heading with Approuver… and Refuser… while it waits, then requestPanel()
 * (Demande, CSR or Objet, Décision) and requestLog() (Journal). What the product knows more of a
 * request (policy, votes, protocol, identity, revocation reason, the CSR itself) are further rows.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Dock, DockBody, Facts, Icon, Pill, RecordList, RecordRow, Section, PemFrame } from '../../components/atelier'
import { usePermission } from '../../hooks'
import { useOpenEntity } from '../../hooks/useOpenEntity'
import { formatDate } from '../../lib/utils'
import { subDayWords } from '../../lib/duration'
import { serialHex } from '../../lib/certificateDetail'
import { issuedNames, requestDeadline, stateOf, requesterOf, lastVote, typeLabel, subjectOf, loadCaIndex, sanLine, requestTitle, isLapsed, approvalsCounted } from './approvalModel'
import { RequestNames, UnprovenNames } from './RequestNames'
import { EarlierVersions, TermsSection } from './RequestTerms'
import { useRequestTerms } from './useRequestTerms'
import { decidesOn, refusalOf } from '../../lib/caScope'
import { KeyCertificateLine } from '../../components/cas/KeyCertificatesChoice'

const when = (d) => formatDate(d, { time: true })

// Name and level of an authority ("Services CA G2 · niveau 2"), for a reader of the CAs; null until known
function useCaLabel(id) {
  const { canRead, canOnCa } = usePermission()
  const [label, setLabel] = useState(null)
  const allowed = !!id && (canOnCa ? canOnCa('read:cas', id) : canRead('cas'))
  useEffect(() => {
    if (!allowed) return undefined
    let live = true
    loadCaIndex().then((index) => { if (live) setLabel(index.get(String(id)) || null) })
    return () => { live = false }
  }, [id, allowed])
  return allowed ? label : null
}

// The names of the request and, for a pair of two authorities, those of the second certificate when this user may read it
function NamesSection({ req, read }) {
  const { t } = useTranslation()
  const s = { ...req.request_summary, ...read?.summary }
  const related = s.related_certificate
  return (
    <>
      <RequestNames id={req.id} names={issuedNames(s)} covered={s.trigger_names} policy={req.policy_name}>
        {s.posed_names?.length > 0 && (
          <p className="notice" data-testid="approval-posed-names"><Icon name="help" /><span>{t('approvals.work.detail.posedNamesOnly')}</span></p>
        )}
        <UnprovenNames names={s.unproven_names} />
      </RequestNames>
      {related && !related.names && (
        <p className="notice" data-testid="approval-related-hidden"><Icon name="help" /><span>{t('approvals.work.detail.relatedHidden')}</span></p>
      )}
      <RequestNames id={`${req.id}-related`} names={related?.names || []} covered={related?.trigger_names} policy={req.policy_name}
        titleKey="approvals.work.detail.relatedNames" />
    </>
  )
}

// The other certificates of a CA's key a revocation takes with it, or leaves valid
function KeyCertificates({ entries, titleKey }) {
  const { t } = useTranslation()
  if (!entries?.length) return null
  return (
    <div className="notice" data-testid={titleKey.split('.').pop()}><Icon name="cert" />
      <div className="notice-lines">
        <p>{t(titleKey)}</p>
        {entries.map((entry) => <p key={entry.fingerprint_sha256}><KeyCertificateLine entry={entry} /></p>)}
      </div>
    </div>
  )
}

export function ApprovalRequestPanel({ req, read }) {
  const { t } = useTranslation()
  const openEntity = useOpenEntity()
  const s = req.request_summary || {}
  const pending = req.status === 'pending' && !isLapsed(req)
  const vote = lastVote(req)
  const caId = s.ca_id || s.target_ca_id
  const ca = useCaLabel(caId)
  const state = stateOf(req, t)
  const gone = req.deleted_certificate
  const target = !gone && (s.certificate_id || req.certificate_id)
  const signing = s.csr || req.request_type === 'csr'
  // A subject goes under its term in a narrow panel only when it is a long one
  const subjectText = req.request_type === 'csr' ? `CN=${s.cn}` : s.cn
  // The authority reads as the mockup's text, and still opens the CA
  const caText = ca?.name ? <>{ca.name} <span className="muted">· {t('cas.tree.level', { level: ca.level })}</span></> : `#${caId}`
  // The terms below say what is issued; what was asked for shows only where they are not known
  const told = !!s.terms
  return (
    <div className="module-detail">
      <TermsSection req={req} read={read} />
      <Section title={t('approvals.work.detail.request')}>
        <Facts items={[
          [t('approvals.work.detail.id'), <span className="mono">#{req.id}</span>],
          [t('common.type'), typeLabel(req, t)],
          [t('approvals.requester'), requesterOf(req, t)],
          [t('approvals.work.detail.submitted'), when(req.created_at)],
          pending && [t('approvals.work.detail.due'), when(requestDeadline(req))],
          { label: t('approvals.work.detail.state'), state: [state.tone, state.label] },
          req.requester_comment && { label: t('approvals.work.detail.reason'), value: req.requester_comment, long: true },
          req.policy_name && [t('approvals.policy'), req.policy_name],
          (req.required_approvals || 1) > 1 && [t('approvals.work.detail.votes'),
            t('approvals.work.votes', { count: approvalsCounted(req), need: req.required_approvals })],
        ]} />
      </Section>
      <Section title={signing ? t('approvals.work.detail.csr') : t('approvals.work.detail.object')}>
        <Facts items={[
          s.cn && { label: t('approvals.work.detail.subject'), value: subjectText, long: subjectText.length > 24 },
          s.description && s.description !== s.cn && { label: t('approvals.work.detail.caName'), value: s.description, long: s.description.length > 24 },
          req.request_type === 'cross_signing' && s.target_ca_id && [t('approvals.work.detail.crossSubject'),
            <button type="button" className="text-link" onClick={() => openEntity('ca', s.target_ca_id)}>#{s.target_ca_id}</button>],
          caId && [t('approvals.work.detail.ca'), <button type="button" className="text-link" onClick={() => openEntity('ca', caId)}>{caText}</button>],
          // The exact seconds of a request below or between whole days (#477)
          // Without expiry (#497): said as such, never as a duration
          !told && s.no_expiry === true && [t('approvals.work.detail.validity'), t('common.noExpiry')],
          !told && !s.no_expiry && s.validity_days && [t('approvals.work.detail.validity'), subDayWords(s.validity_seconds, t) || t('approvals.work.detail.days', { count: s.validity_days })],
          s.template_id && [t('certificates.template'), s.template_name || `#${s.template_id}`],
          !told && s.key_type && [t('common.keyType'), s.key_type],
          s.organization?.length > 0 && { label: t('common.organization'), value: s.organization.join(', '), long: s.organization.join(', ').length > 24 },
          s.organizational_unit?.length > 0 && { label: t('common.orgUnit'), value: s.organizational_unit.join(', '), long: s.organizational_unit.join(', ').length > 24 },
          s.extra_san?.length > 0 && [t('approvals.work.detail.extraSan'),
            <>{s.extra_san.map((v, i) => <span key={i}>{i > 0 && <br />}{sanLine(v, t)}</span>)}</>],
          s.csr_id && [t('approvals.work.detail.csrId'), `#${s.csr_id}`],
          target && [t('approvals.certificateId'), <button type="button" className="text-link" onClick={() => openEntity('certificate', target)}>#{target}</button>],
          gone && { label: t('approvals.certificateId'), value: t('approvals.work.detail.certificateDeleted', { serial: serialHex(gone.serial_number) }), long: true },
          // Written as the certificate's inspector writes it, so the two read alike
          s.serial_number && { label: t('approvals.summarySerial'), value: serialHex(s.serial_number), kind: 'hex', long: serialHex(s.serial_number).length > 23 },
          s.reason && [t('revocation.reasonLabel'), t(`revocation.reasons.${s.reason}`, s.reason)],
          s.invalidity_at && [t('approvals.summaryInvalidity'), formatDate(s.invalidity_at)],
          s.trigger === 'auto' && [t('approvals.summaryTrigger'), t('approvals.triggerScheduler')],
          s.protocol && [t('approvals.summaryProtocol'), `${s.protocol.toUpperCase()}${s.operation ? ` (${s.operation})` : ''}`],
          s.protocol && (s.identity
            ? { label: t('approvals.summaryIdentity'), value: <span className="mono">{s.identity}</span>, long: true }
            : { label: t('approvals.summaryIdentity'), absent: '—' }),
          !told && s.key_usage?.length > 0 && { label: t('approvals.summaryKeyUsage'), value: <span className="mono">{s.key_usage.join(', ')}</span>, long: true },
          !told && s.extra_ekus?.length > 0 && { label: t('approvals.summaryExtraEkus'), value: <span className="mono">{s.extra_ekus.join(', ')}</span>, long: true },
          !told && s.custom_extensions?.length > 0 && { label: t('customExtensions.title'), long: true,
            value: s.custom_extensions.map((e, i) => (
              <span key={i} className="mono">{i > 0 && <br />}{e.oid}{e.critical && ` (${t('certificates.issueForm.critical')})`}{t('work.sep')}{e.value}</span>)) },
          !told && s.ocsp_must_staple === true && [t('approvals.work.detail.mustStaple'), t('common.yes')],
          s.override_unique_subject === true && { label: t('cas.uniqueSubject'), value: t('approvals.work.detail.uniqueExempt'), long: true },
        ]} />
        {s.others_only === true && (
          <p className="notice" data-testid="approval-others-only"><Icon name="help" /><span>{t('approvals.work.detail.othersOnly')}</span></p>
        )}
        <EarlierVersions summary={s} />
        <KeyCertificates entries={s.other_certificates} titleKey="approvals.work.detail.otherCertificates" />
        <KeyCertificates entries={s.certificates_left} titleKey="approvals.work.detail.certificatesLeft" />
        {s.reason_only === true && (
          <p className="notice" data-testid="approval-reason-only"><Icon name="help" /><span>{t('approvals.work.detail.reasonOnly')}</span></p>
        )}
      </Section>
      <NamesSection req={req} read={read} />
      {s.csr && <Section title={t('approvals.summaryCsr')}><PemFrame label={t('approvals.summaryCsr')}>{s.csr}</PemFrame></Section>}
      {!pending && (
        <Section title={t('approvals.work.detail.decision')}>
          <Facts items={[
            { label: t('approvals.work.detail.decision'), state: [state.tone, state.label] },
            vote && [t('approvals.work.detail.by'), vote.username],
            req.resolved_at && [t('approvals.work.detail.on'), when(req.resolved_at)],
            vote?.comment
              ? { label: t('approvals.work.dialog.reason'), value: vote.comment, long: true }
              : { label: t('approvals.work.dialog.reason'), absent: t('approvals.work.detail.noReason') },
          ]} />
        </Section>
      )}
    </div>
  )
}

const voteLabel = (v, t) => t(v.outdated ? 'approvals.terms.voteOutdated' : v.void ? 'approvals.work.log.void'
  : `approvals.work.log.${{ approve: 'approved', cancel: 'cancelled' }[v.action] || 'rejected'}`)

/** The mockup's journal(): what happened, its detail under it, who and when on the right. */
export function ApprovalLog({ req }) {
  const { t } = useTranslation()
  const entries = [
    { at: req.created_at, label: t('approvals.work.log.submitted'), meta: t('approvals.work.log.what', { what: typeLabel(req, t), subject: subjectOf(req) }), actor: requesterOf(req, t) },
    ...(req.approvals || []).map((v) => ({
      at: v.timestamp,
      label: voteLabel(v, t),
      meta: v.void ? t(`approvals.work.void.${v.void}`) : v.comment || t('approvals.work.log.noReason'),
      actor: v.username,
    })),
    ['expired', 'cancelled'].includes(req.status) && req.resolved_at && !req.approvals?.some((v) => v.action === 'cancel')
      && { at: req.resolved_at, label: t(`approvals.work.log.${req.status}`), meta: '' },
  ].filter(Boolean).sort((a, b) => new Date(b.at) - new Date(a.at))
  return (
    <RecordList empty={t('approvals.work.log.none')}>
      {entries.map((e, i) => (
        <RecordRow key={i} title={e.label} meta={e.meta || undefined}
          badge={<span className="rl-meta">{[e.actor, when(e.at)].filter(Boolean).join(' · ')}</span>} />
      ))}
    </RecordList>
  )
}

/**
 * The two decision buttons of the mockup (decisionButtons()), named after the request when given.
 * `refused` holds the server's refusal of each decision for this user (decision_rights): that button goes, its reason shows.
 */
export function DecisionButtons({ onDecide, disabled, name, refused }) {
  const { t } = useTranslation()
  const reason = refused?.approve || refused?.reject
  return (
    <>
      {!refused?.approve && <Btn icon="check" write disabled={disabled || undefined} data-decision="approve" onClick={() => onDecide('approve')}
        aria-label={name ? t('approvals.work.approveNamed', { name }) : undefined}>{t('approvals.work.approveAsk')}</Btn>}
      {!refused?.reject && <Btn tone="quiet" icon="refuse" write disabled={disabled || undefined} data-decision="refuse" onClick={() => onDecide('reject')}
        aria-label={name ? t('approvals.work.rejectNamed', { name }) : undefined}>{t('approvals.work.rejectAsk')}</Btn>}
      {reason && <span className="small muted" data-refusal={reason}>{t(`approvals.work.cannot.${reason}`)}</span>}
    </>
  )
}

/** The dock of the open request; onDecide(kind) asks for a decision on it. */
export function ApprovalDock({ req: listed, section, onSection, onClose, onDecide }) {
  const { t } = useTranslation()
  const { canWrite, canOnCa, canAny } = usePermission()
  const read = useRequestTerms(listed)
  // The approvals and the rights of now: one given on earlier terms no longer counts, and may be given again
  const req = { ...listed, approvals: read.data?.approvals || listed.approvals, decision_rights: read.data?.decision_rights || listed.decision_rights }
  const title = requestTitle(req, t)
  const state = stateOf(req, t)
  // Decided on the request's own CA when write:approvals holds on some CAs only (#464)
  const mayDecide = canOnCa ? decidesOn(req, { canAny, canOnCa }) : canWrite('approvals')
  const decidable = req.status === 'pending' && !isLapsed(req) && (mayDecide || !!refusalOf(req))
  return (
    <Dock label={t('atelier.detailOf', { name: t('common.approvals') })} tabsLabel={t('atelier.openItem')} activeKey={req.id}
      tabs={[{ key: req.id, title, icon: 'approve' }]} onClose={onClose}>
      <DockBody icon="approve" title={title} badge={<Pill label={state.label} tone={state.tone} />}
        actions={decidable && <DecisionButtons onDecide={onDecide} name={title} refused={req.decision_rights} />}
        sections={[['request', t('approvals.work.sections.request')], ['log', t('approvals.work.sections.log')]]}
        section={section} onSection={onSection} sectionsLabel={t('atelier.sectionsOf', { name: title })}>
        {section === 'log' ? <ApprovalLog req={req} /> : <ApprovalRequestPanel req={req} read={read} />}
      </DockBody>
    </Dock>
  )
}
