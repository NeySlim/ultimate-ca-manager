/** Last step of the PKI assistant: what the issuing CA's certificate carries, its CRLs, and where to go next. */
import { useTranslation } from 'react-i18next'
import { CommandBlock } from '../../components/atelier/CommandBlock'
import { TextLink } from '../../components/atelier/Btn'
import { Pill } from '../../components/atelier/Pill'
import { TrustRootLink } from './TrustRootLink'
import { nameOfCA } from './caTree'
import { POINTERS, pointerActive, pointerReport } from './pkiSetup'

const P = 'cas.pkiWizard.'
const STATE_TONES = { present: 'good', https: 'warn', missing: 'bad', notRequested: 'muted' }

export function PkiWizardCheck({ report, rootId, rootTargets, createdRoot, pointerName, dateOf, canCrl, close }) {
  const { t } = useTranslation()
  if (!report) return <p className="muted small">{t('common.loading')}</p>
  const rows = pointerReport(report.root, report.issuing, rootTargets, { createdRoot })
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
          <li><TrustRootLink /></li>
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
