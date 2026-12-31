/**
 * What approving a request issues, as the server read it from the issuance itself: the panel and the
 * decision dialog show this same list. A CA is said first, the usages that act for others stand out.
 */
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Facts, Icon, Pill, Section } from '../../components/atelier'
import { formatDate } from '../../lib/utils'
import { serialHex } from '../../lib/certificateDetail'
import { DAY_SECONDS, subDayWords } from '../../lib/duration'
import { issuedNames, nameLine } from './approvalModel'
import { UnprovenNames } from './RequestNames'
import { ISSUE_NOTHING, useRequestTerms } from './useRequestTerms'
import { oldChoiceText } from '../../lib/previousVersions'

const TYPE_LABELS = { server_cert: 'server', client_cert: 'client', combined_cert: 'combined', code_signing: 'codeSigning', email_cert: 'email' }
const USAGES = ['serverAuth', 'clientAuth', 'codeSigning', 'emailProtection', 'timeStamping', 'OCSPSigning', 'msSmartcardLogin', 'msCertificateRequestAgent', 'anyExtendedKeyUsage']

const fieldsText = (fields, t) => fields.map((f) => t(`approvals.terms.fields.${f}`)).join(', ')
const mono = (values) => <span className="mono">{values.map((v, i) => <span key={i}>{i > 0 && <br />}{v}</span>)}</span>
const long = (label, value) => ({ label, value, long: true })
const usageText = (usage, t) => (USAGES.includes(usage.name) ? t(`approvals.terms.usage.${usage.name}`)
  : usage.name === usage.oid ? usage.oid : `${usage.name} (${usage.oid})`)

function validityOf(terms, t) {
  if (terms.no_expiry) return t('common.noExpiry')
  if (terms.ends_with_ca) return t('approvals.terms.untilCaEnds', { date: formatDate(terms.not_after) })
  if (terms.fixed_end) return t('approvals.terms.until', { date: formatDate(terms.not_after) })
  // The exact seconds of a duration that is no whole number of days (#477)
  return subDayWords(terms.validity_seconds, t) || t('approvals.work.detail.days', { count: Math.round(terms.validity_seconds / DAY_SECONDS) })
}

/** Where the key certified for a CA is, from its *request*: made at the approval, in an HSM, or already another's. */
function keyOf({ key_origin: origin, hsm } = {}, t) {
  if (origin === 'hsm') return t('approvals.terms.keyHsm', { provider: hsm?.provider || '', key: hsm?.key || '' })
  return origin === 'generated' ? t('approvals.terms.keyGenerated') : null
}

/** The list itself; *ca* names the authority where nothing else does, *request* what the terms do not hold. */
export function IssuedTerms({ terms, ca, cn, request }) {
  const { t } = useTranslation()
  const isCa = terms.kind === 'ca'
  const usages = terms.extended_key_usage || []
  const constraints = terms.name_constraints
  const names = (list) => mono(list.map((n) => nameLine(n, t)))
  const type = TYPE_LABELS[terms.cert_type]
  return (
    <>
      {isCa && <div className="notice bad" data-testid="terms-ca"><Icon name="warning" /><span><strong>{t('approvals.terms.caTitle')}</strong> {t('approvals.terms.caText')}
        {request?.key_origin === 'outside' && <> {t('approvals.terms.keyOutside')}</>}</span></div>}
      <Facts data-testid="issued-terms" items={[
        [t('approvals.terms.kind'), isCa ? t('common.intermediateCA')
          : type ? t('approvals.terms.leafOf', { type: t(`certificates.certTypes.${type}`) }) : t('approvals.terms.leaf')],
        isCa && [t('approvals.terms.pathLength'), terms.path_length === null ? t('approvals.terms.pathUnlimited')
          : terms.path_length === 0 ? t('approvals.terms.pathNone') : String(terms.path_length)],
        constraints?.permitted?.length > 0 && long(t('approvals.terms.permitted'), names(constraints.permitted)),
        constraints?.excluded?.length > 0 && long(t('approvals.terms.excluded'), names(constraints.excluded)),
        ca && [t('approvals.work.detail.ca'), ca],
        terms.fixed_start && [t('approvals.terms.start'), formatDate(terms.not_before, { time: true })],
        [t('approvals.work.detail.validity'), validityOf(terms, t)],
        terms.subject && terms.subject !== `CN=${cn}` && long(t('approvals.terms.subject'), <span className="mono">{terms.subject}</span>),
        terms.key_type && [t('common.keyType'), terms.key_type],
        isCa && keyOf(request, t) && long(t('approvals.terms.keyWhere'), keyOf(request, t)),
        // The key exists already: its fingerprint is what an approver compares with the one its holder gives
        isCa && terms.public_key && { label: t('approvals.terms.keyFingerprint'), value: <span className="mono">{terms.public_key}</span>, long: true },
        terms.signature_algorithm && [t('approvals.terms.signature'), terms.signature_algorithm.replace(/_/g, ' ').replace(/^sha\d+ .*/, (name) => name.toUpperCase())],
        (usages.length > 0 || !isCa) && { ...long(t('approvals.terms.usages'), usages.length
          ? <span className="term-usages">{usages.map((u) => (u.sensitive
            ? <Pill key={u.oid} tone="warn" icon="warning" label={usageText(u, t)} /> : <span key={u.oid}>{usageText(u, t)}</span>))}</span>
          : t('approvals.terms.anyUsage')) },
        !terms.key_usage_as_usual && long(t('approvals.summaryKeyUsage'), terms.key_usage?.length ? mono([terms.key_usage.join(', ')]) : t('approvals.terms.anyUsage')),
        terms.ocsp_nocheck && long(t('approvals.terms.nocheck'), <Pill tone="warn" icon="warning" label={t('approvals.terms.nocheckText')} />),
        terms.tls_features?.length > 0 && [t('approvals.terms.tlsFeatures'), terms.tls_features.map((f) => (f === 'status_request' ? t('approvals.work.detail.mustStaple') : f)).join(', ')],
        terms.policies?.length > 0 && long(t('approvals.terms.policies'),
          mono(terms.policies.flatMap((p) => [p.name ? `${p.oid} (${p.name})` : p.oid, ...(p.cps || [])]))),
        terms.crl_distribution_points?.length > 0 && long(t('approvals.terms.crl'), mono(terms.crl_distribution_points)),
        terms.authority_info_access?.length > 0 && long(t('approvals.terms.aia'), mono(terms.authority_info_access.map((v) => v.replace(':', ': ')))),
        terms.extensions?.length > 0 && long(t('approvals.terms.extensions'), <span className="mono">{terms.extensions.map((e, i) => (
          <span key={i}>{i > 0 && <br />}{e.name ? `${e.name} (${e.oid})` : e.oid}{e.critical && ` (${t('certificates.issueForm.critical')})`}{e.value && <>{t('work.sep')}{e.value}</>}</span>))}</span>),
        terms.critical?.length > 0 && long(t('approvals.terms.critical'), mono(terms.critical)),
        terms.old_certificate && long(t('previousVersions.choice.label'), oldChoiceText(terms.old_certificate, t)),
      ]} />
    </>
  )
}

/** What *read* (useRequestTerms) says, in words: the terms, what changed, or why they cannot be told. */
export function TermsRead({ cn, read, ca }) {
  const { t } = useTranslation()
  const summary = read.summary || read.data || {}
  if (read.status === 'reading') return <p className="muted small" role="status">{t('approvals.terms.reading')}</p>
  if (read.status === 'failed') {
    return (
      <div className="notice bad" role="alert"><Icon name="warning" /><span>{t('approvals.terms.readFailed')}{read.error ? ` ${read.error}` : ''}{' '}
        <button type="button" className="text-link" onClick={read.again}>{t('table.retry')}</button></span></div>
    )
  }
  const { terms } = summary
  const renewal = terms?.renewal_changes
  return (
    <>
      {summary.terms_error && <div className="notice bad" data-testid="terms-error"><Icon name="warning" /><span>{t('approvals.terms.error')}{' '}{summary.terms_error}</span></div>}
      {summary.terms_changed?.length > 0 && (
        <div className="notice warn" data-testid="terms-changed"><Icon name="warning" /><span>{t('approvals.terms.changed', { fields: fieldsText(summary.terms_changed, t) })}</span></div>
      )}
      {terms && renewal && (renewal.length > 0
        ? <div className="notice warn" data-testid="terms-renewal"><Icon name="warning" /><span>{t('approvals.terms.renewalChanged', { fields: fieldsText(renewal, t) })}</span></div>
        : <p className="muted small" data-testid="terms-renewal">{t('approvals.terms.renewalSame')}</p>)}
      {terms && <IssuedTerms terms={terms} ca={ca} cn={cn} request={summary} />}
      {terms?.related && <>
        <p className="muted small">{t('approvals.terms.related')}</p>
        <IssuedTerms terms={terms.related} />
      </>}
    </>
  )
}

/** The section of the panel; nothing for a request that issues nothing or that tells nothing. */
export function TermsSection({ req, read }) {
  const { t } = useTranslation()
  const { summary } = read
  if (ISSUE_NOTHING.includes(req.request_type)
    || (read.status === 'ready' && !summary.terms && !summary.terms_error)) return null
  const title = req.status === 'pending' ? 'title' : req.status === 'approved' ? 'titleIssued' : 'titleAsked'
  return <Section title={t(`approvals.terms.${title}`)}><TermsRead cn={req.request_summary?.cn} read={read} /></Section>
}

// The names a decision shows at once; the others are one click away
const NAMES_SHOWN = 5

/** The names a decision bears on, those its policy covers first. */
function DecisionNames({ summary }) {
  const { t } = useTranslation()
  const { trigger_names: covered = [] } = summary
  const names = issuedNames(summary)
  if (!names.length) return null
  const ordered = [...names.filter((n) => covered.includes(n)), ...names.filter((n) => !covered.includes(n))]
  const list = (some) => <span className="mono">{some.map((n, i) => <span key={n}>{i > 0 && <br />}{nameLine(n, t)}</span>)}</span>
  const rest = ordered.slice(NAMES_SHOWN)
  return (
    <div className="decision-names" data-testid="decision-names">
      <strong>{t('approvals.work.detail.names', { total: names.length })}</strong>
      {list(ordered.slice(0, NAMES_SHOWN))}
      {rest.length > 0 && <details><summary>{t('bulk.andMore', { count: rest.length })}</summary>{list(rest)}</details>}
    </div>
  )
}

/** The earlier certificates, still valid when asked, that a revocation takes with the one it names. */
export function EarlierVersions({ summary }) {
  const { t } = useTranslation()
  const rows = [...(summary?.previous_certificates || []), ...(summary?.related_certificate?.previous_certificates || [])]
  if (!rows.length) return null
  return (
    <div className="notice warn" style={{ marginTop: 12 }} data-testid="approval-previous-versions"><Icon name="archive" />
      <div className="notice-lines">
        <p>{t('approvals.work.detail.previousVersions')}</p>
        {rows.map((row) => (
          <p key={row.serial_number} style={{ overflowWrap: 'anywhere' }}>{t('cas.keyCerts.until', { date: formatDate(row.valid_to), serial: serialHex(row.serial_number) })}</p>
        ))}
      </div>
    </div>
  )
}

/** The terms and the names of *req* in the decision dialog; onRead tells the digest read, null until then. */
export function DecisionTerms({ req, ca, onRead }) {
  const read = useRequestTerms(req)
  const tell = useRef(onRead)
  tell.current = onRead
  const ready = read.status === 'ready'
  const digest = ready ? read.summary.terms?.digest || '' : null
  useEffect(() => { tell.current(req.id, digest) }, [req.id, digest])
  const summary = { ...req.request_summary, ...read.summary }
  const names = <><DecisionNames summary={summary} /><UnprovenNames names={summary.unproven_names} /><EarlierVersions summary={summary} /></>
  if (ISSUE_NOTHING.includes(req.request_type)) return names
  return (
    <>
      <div className="decision-terms" data-testid="decision-terms"><TermsRead cn={req.request_summary?.cn} read={read} ca={ca} /></div>
      {names}
    </>
  )
}

