/**
 * What approving a request issues, as the server read it from the issuance itself: the panel and the
 * decision window show this same list. A CA is said first, the usages that act for others stand out.
 */
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Warning } from '@phosphor-icons/react'
import { Badge } from '../../components'
import { formatDate, cn } from '../../lib/utils'
import { ISSUE_NOTHING, useRequestTerms } from './useRequestTerms'

const TYPE_LABELS = { server_cert: 'server', client_cert: 'client', combined_cert: 'combined', code_signing: 'codeSigning', email_cert: 'email' }
const USAGES = ['serverAuth', 'clientAuth', 'codeSigning', 'emailProtection', 'timeStamping', 'OCSPSigning', 'msSmartcardLogin', 'msCertificateRequestAgent', 'anyExtendedKeyUsage']
const DAY_SECONDS = 86400

const fieldsText = (fields, t) => fields.map((f) => t(`approvals.terms.fields.${f}`)).join(', ')
const usageText = (usage, t) => (USAGES.includes(usage.name) ? t(`approvals.terms.usage.${usage.name}`)
  : usage.name === usage.oid ? usage.oid : `${usage.name} (${usage.oid})`)
const lines = (values) => (values?.length ? <span className="font-mono whitespace-pre-line break-all">{values.join('\n')}</span> : null)

function validityOf(terms, t) {
  if (terms.ends_with_ca) return t('approvals.terms.untilCaEnds', { date: formatDate(terms.not_after) })
  return t('templates.validityDays', { count: Math.round(terms.validity_seconds / DAY_SECONDS) })
}

function Notice({ tone = 'warning', children, ...rest }) {
  return (
    <div {...rest} className={cn('flex items-start gap-2 rounded-lg p-3 text-sm text-text-primary',
      tone === 'danger' ? 'status-danger-bg' : 'status-warning-bg')}>
      <Warning size={16} weight="fill" className={cn('mt-0.5 shrink-0', tone === 'danger' ? 'status-danger-text' : 'status-warning-text')} /><span className="min-w-0 break-words">{children}</span>
    </div>
  )
}

function Highlighted({ children }) {
  return (
    <span className="inline-flex items-start gap-1 rounded px-2 py-0.5 text-xs font-semibold status-warning-bg text-text-primary">
      <Warning size={12} weight="fill" className="mt-0.5 shrink-0 status-warning-text" />{children}
    </span>
  )
}

/** The list itself; *issuer*: name the authority, where nothing else does. */
export function IssuedTerms({ terms, cn: name, issuer, template }) {
  const { t } = useTranslation()
  const isCa = terms.kind === 'ca'
  const usages = terms.extended_key_usage || []
  const type = TYPE_LABELS[terms.cert_type]
  const rows = [
    [t('approvals.terms.kind'), isCa ? t('common.intermediateCA')
      : type ? t('approvals.terms.leafOf', { type: t(`certificates.certTypes.${type}`) }) : t('approvals.terms.leaf')],
    isCa && [t('approvals.terms.pathLength'), terms.path_length === null ? t('approvals.terms.pathUnlimited')
      : terms.path_length === 0 ? t('approvals.terms.pathNone') : String(terms.path_length)],
    [t('approvals.terms.permitted'), lines(terms.name_constraints?.permitted)],
    [t('approvals.terms.excluded'), lines(terms.name_constraints?.excluded)],
    issuer && [t('common.issuingCA'), terms.issuer],
    [t('approvals.terms.validity'), validityOf(terms, t)],
    [t('certificates.template'), template],
    terms.subject !== `CN=${name}` && [t('approvals.terms.subject'), lines(terms.subject ? [terms.subject] : [])],
    [t('common.keyType'), terms.key_type],
    [t('approvals.terms.signature'), terms.signature_algorithm?.replace(/_/g, ' ')],
    (usages.length > 0 || !isCa) && [t('approvals.terms.usages'), usages.length
      ? <span className="flex flex-wrap gap-1.5">{usages.map((u) => (u.sensitive
        ? <Highlighted key={u.oid}>{usageText(u, t)}</Highlighted> : <span key={u.oid}>{usageText(u, t)}</span>))}</span>
      : t('approvals.terms.anyUsage')],
    !terms.key_usage_as_usual && [t('approvals.terms.keyUsage'), lines(terms.key_usage) || t('approvals.terms.anyUsage')],
    terms.ocsp_nocheck && [t('approvals.terms.nocheck'), <Highlighted key="nocheck">{t('approvals.terms.nocheckText')}</Highlighted>],
    terms.tls_features?.length > 0 && [t('approvals.terms.tlsFeatures'),
      terms.tls_features.map((f) => (f === 'status_request' ? 'OCSP Must-Staple' : f)).join(', ')],
    [t('approvals.terms.policies'), lines(terms.policies?.flatMap((p) => [p.name ? `${p.oid} (${p.name})` : p.oid, ...(p.cps || [])]))],
    [t('approvals.terms.crl'), lines(terms.crl_distribution_points)],
    [t('approvals.terms.aia'), lines(terms.authority_info_access)],
    [t('approvals.terms.extensions'), lines(terms.extensions?.map((e) => (
      `${e.name ? `${e.name} (${e.oid})` : e.oid}${e.critical ? ` (${t('customExtensions.critical')})` : ''} ${e.value ?? ''}`)))],
    [t('approvals.terms.critical'), lines(terms.critical)],
  ].filter((row) => row && row[1])
  return (
    <>
      {isCa && <Notice tone="danger" data-testid="terms-ca"><strong>{t('approvals.terms.caTitle')}</strong> {t('approvals.terms.caText')}</Notice>}
      <dl data-testid="issued-terms" className="space-y-1.5 text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="grid grid-cols-1 sm:grid-cols-[10rem_1fr] sm:gap-2">
            <dt className="text-text-tertiary">{label}</dt>
            <dd className="text-text-primary min-w-0 break-words">{value}</dd>
          </div>
        ))}
      </dl>
    </>
  )
}

/** Every name a request asks for, of any type; first those that brought its policy. Plain text only. */
export function RequestNames({ summary }) {
  const { t } = useTranslation()
  const names = summary?.names || []
  const covered = new Set(summary?.trigger_names || [])
  const ordered = [...names.filter((n) => covered.has(n)), ...names.filter((n) => !covered.has(n))]
  return (
    <>
      {summary?.unreadable && <p role="alert" className="text-sm text-status-danger">{t('approvals.unreadable')}</p>}
      {names.length > 0 && (
        <div>
          <h4 className="text-sm font-semibold text-text-primary mb-2">{t('approvals.names', { total: names.length })}</h4>
          <ul aria-label={t('approvals.names', { total: names.length })} className="space-y-1 text-sm max-h-64 overflow-y-auto">
            {ordered.map((name) => (
              <li key={name} className="flex items-start justify-between gap-2">
                <span className="font-mono text-text-primary break-all">{name}</span>
                {covered.has(name) && <Badge variant="warning">{t('approvals.nameCovered')}</Badge>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}

/** What *read* (useTermsRead) says, in words: the terms, what changed, or why they cannot be told. */
export function TermsRead({ cn: name, read, issuer }) {
  const { t } = useTranslation()
  const { summary } = read
  if (read.status === 'reading') return <p role="status" className="text-sm text-text-tertiary">{t('approvals.terms.reading')}</p>
  if (read.status === 'failed') {
    return (
      <Notice tone="danger" role="alert">{t('approvals.terms.readFailed')}{read.error ? ` ${read.error}` : ''}{' '}
        <button type="button" className="underline" onClick={read.again}>{t('approvals.terms.retry')}</button></Notice>
    )
  }
  const { terms } = summary
  const renewal = terms?.renewal_changes
  const template = summary.template_name || (summary.template_id ? `#${summary.template_id}` : '')
  return (
    <>
      {summary.terms_error && <Notice tone="danger" data-testid="terms-error">{t('approvals.terms.error')} {summary.terms_error}</Notice>}
      {summary.terms_changed?.length > 0 && (
        <Notice data-testid="terms-changed">{t('approvals.terms.changed', { fields: fieldsText(summary.terms_changed, t) })}</Notice>
      )}
      {terms && renewal && (renewal.length > 0
        ? <Notice data-testid="terms-renewal">{t('approvals.terms.renewalChanged', { fields: fieldsText(renewal, t) })}</Notice>
        : <p data-testid="terms-renewal" className="text-sm text-text-tertiary">{t('approvals.terms.renewalSame')}</p>)}
      {terms && <IssuedTerms terms={terms} cn={name} issuer={issuer} template={template} />}
      {terms?.related && <>
        <p className="text-sm text-text-tertiary">{t('approvals.terms.related')}</p>
        <IssuedTerms terms={terms.related} issuer={issuer} />
      </>}
    </>
  )
}

/** The section of the panel; nothing for a request that issues nothing or that tells nothing. */
export function TermsSection({ req }) {
  const { t } = useTranslation()
  const read = useRequestTerms(req)
  if (ISSUE_NOTHING.includes(req.request_type)
    || (read.status === 'ready' && !read.summary.terms && !read.summary.terms_error)) return null
  const title = req.status === 'pending' ? 'title' : req.status === 'approved' ? 'titleIssued' : 'titleAsked'
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-semibold text-text-primary">{t(`approvals.terms.${title}`)}</h4>
      <TermsRead cn={req.request_summary?.cn} read={read} issuer />
    </div>
  )
}

/** The terms of *req* in the decision window; onRead tells the digest read, null until then. */
export function DecisionTerms({ req, onRead }) {
  const read = useRequestTerms(req)
  const tell = useRef(onRead)
  tell.current = onRead
  const digest = read.status === 'ready' ? read.summary.terms?.digest || '' : null
  useEffect(() => { tell.current(digest) }, [digest])
  if (ISSUE_NOTHING.includes(req.request_type)) return null
  return <div data-testid="decision-terms" className="space-y-2"><TermsRead cn={req.request_summary?.cn} read={read} issuer /></div>
}
