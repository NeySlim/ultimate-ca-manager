/**
 * The dock of an order of the ACME client: domains, order facts, the pending challenge (the TXT
 * record, or the HTTP-01 URL and file), the error, and every action the order allows (verify,
 * check, finalize, view, download, renew, automatic renewal, delete).
 */
import { useTranslation } from 'react-i18next'
import { Select } from '../../components/atelier/Form'
import { ActionMenu, Btn, Dock, DockBody, Section, Facts, Pill } from '../../components/atelier'
import { downloadBlob } from '../../lib/utils'
import { stateLabel } from '../../lib/stateLabel'
import { dateTimeOf } from '../admin/adminDates'
import { Notice } from '../protocols/atelierParts'
import { copyRow, fact } from '../../components/atelier/facts'
import { http01Url } from '../protocols/protocolStates'
import { environmentLabel } from './environmentLabel'

export const MANUAL_DNS = 'manual'
/** Whether the operator creates the TXT record of *order*: no provider, or the one that writes nothing. */
export const writtenByHand = (order, dnsProviders = []) => order.challenge_type === 'dns-01' && !order.is_proxy_order
  && (order.dns_provider_id == null || dnsProviders.find((p) => p.id === order.dns_provider_id)?.provider_type === 'manual')
const ORDER_TONES = { valid: 'good', issued: 'good', ready: 'good', pending: 'warn', processing: 'warn', validating: 'warn', invalid: 'bad' }

export default function OrderDetailPanel({ order, onClose, onDownloadCert, onViewCertificate, onRenewCertificate, onVerifyChallenge, onCheckOrderStatus,
  onFinalizeOrder, onDeleteOrder, onToggleRenewal, dnsProviders = [], onChangeDnsProvider, canWrite = false, canDelete = false }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const name = order.primary_domain || order.domains?.[0] || t('common.unknown')
  const status = String(order.status || '').toLowerCase()
  const proxy = order.is_proxy_order
  const pill = <Pill label={stateLabel(t, order.status)} tone={ORDER_TONES[status] || 'muted'} />
  // Same states as the API: a finished order, or a valid one that holds its certificate
  const settled = ['issued', 'invalid', 'expired'].includes(status) || (status === 'valid' && !!order.certificate_id)
  const canChangeProvider = canWrite && settled && !proxy && !order.opened_by_renewal && order.challenge_type === 'dns-01' && !!onChangeDnsProvider
  // 'manual' stands for a null dns_provider_id: an order placed with manual DNS has no provider row
  const providerOptions = [{ value: MANUAL_DNS, label: t('acme.manualDns') }, ...dnsProviders
    .filter((p) => p.enabled !== false || p.id === order.dns_provider_id).map((p) => ({ value: String(p.id), label: p.name }))]
  const byHand = writtenByHand(order, dnsProviders)
  const issued = status === 'issued' || (status === 'valid' && (order.certificate_id || order.error_message))

  return (
    <Dock label={t('atelier.detailOf', { name: t('acme.letsEncryptOrders') })} tabsLabel={t('atelier.openItem')} activeKey={order.id}
      tabs={[{ key: order.id, title: name, icon: 'refresh' }]} onClose={onClose}>
      <DockBody icon="refresh" title={name} badge={pill} section="order" onSection={() => {}}
        sectionsLabel={t('atelier.sectionsOf', { name })} sections={[['order', t('acme.orderInfo')]]}
        actions={<>
          {!proxy && canWrite && ['pending', 'processing'].includes(status) && <Btn tone="primary" icon="send" id="acme-order-verify" onClick={() => onVerifyChallenge(order)}>{t(byHand ? 'acme.recordAdded' : 'acme.verifyChallenge')}</Btn>}
          {!proxy && canWrite && status === 'validating' && <>
            <Btn icon="search" onClick={() => onCheckOrderStatus(order)}>{t('acme.checkStatus')}</Btn>
            <Btn icon="send" onClick={() => onVerifyChallenge(order)}>{t('acme.retryVerification')}</Btn>
          </>}
          {!proxy && canWrite && ['ready', 'processing'].includes(status) && <Btn icon="check" onClick={() => onFinalizeOrder(order)}>{t('acme.finalize')}</Btn>}
          {order.certificate_id && <Btn icon="eye" onClick={() => onViewCertificate(order)}>{t('common.viewCertificate')}</Btn>}
          {!proxy && canWrite && issued && <Btn icon="refresh" write onClick={() => onRenewCertificate(order)}>{t('acme.renewNow')}</Btn>}
          <ActionMenu label={t('inspector.moreActions', { name: name })} name={name} items={[
            canDelete && { id: 'delete', icon: 'trash', label: t('common.delete'), danger: true, write: true, onClick: () => onDeleteOrder(order) },
          ]} />
        </>}>
        <div className="module-detail">
          <Section title={t('acme.orderInfo')}>
            <Facts items={[
              { label: t('acme.domains'), value: (order.domains || []).join(', ') || name, long: (order.domains || []).length > 1 },
              [t('acme.environment'), environmentLabel(t, order.environment)],
              fact(t('acme.method'), order.challenge_type?.toUpperCase()),
              !canChangeProvider && [t('acme.provider'), order.dns_provider_name || t('acme.manualDns')],
              order.is_proxy_order && (order.account_email || order.account_short_id) && [t('acme.account'), order.account_email || `${order.account_short_id}…`],
              [t('atelier.state'), pill],
              fact(t('common.created'), dateTimeOf(order.created_at, locale)),
              order.expires_at && [t('common.expires'), dateTimeOf(order.expires_at, locale)],
              order.renewal_failures > 0 && {
                label: t('acme.renewalFailuresLabel'), value: t('acme.renewalFailures', { count: order.renewal_failures }),
                sub: order.last_error_at ? t('acme.renewalLastFailure', { date: dateTimeOf(order.last_error_at, locale) }) : undefined,
              },
            ]} />
            {order.error_message && <Notice tone="bad" role="alert">{order.error_message}</Notice>}
            {order.renewal_retry_daily && <Notice tone="warn">{t('acme.renewalRetryDaily')}</Notice>}
            {proxy && <Notice>{t('acme.proxyOrderClientDriven')}</Notice>}
            {canChangeProvider && (
              <Select id="order-dns-provider" label={t('acme.changeDnsProvider')} value={order.dns_provider_id == null ? MANUAL_DNS : String(order.dns_provider_id)}
                options={providerOptions} onChange={(v) => v && onChangeDnsProvider(order, v === MANUAL_DNS ? null : Number(v))} />
            )}
            {!proxy && !order.opened_by_renewal && onToggleRenewal && (
              <label className="checkbox-line">
                <input type="checkbox" checked={order.renewal_enabled !== false} disabled={!canWrite || undefined} onChange={(e) => onToggleRenewal(order, e.target.checked)} />
                {t('acme.orderAutoRenew')}
              </label>
            )}
          </Section>
          {/* The record the operator wrote stays readable while the CA checks it */}
          {(status === 'pending' || (byHand && ['processing', 'validating'].includes(status))) && order.challenges && (
            <Section title={t('acme.pendingChallenge')}>
              {byHand && status === 'pending' && <p className="muted small" data-testid="acme-by-hand">{t('acme.recordAddedHint')}</p>}
              {order.challenge_type === 'http-01' && <p className="muted small">{t('acme.http01Hint')}</p>}
              {Object.entries(order.challenges).map(([domain, data]) => (
                <div key={domain} className="acme-challenge">
                  <Facts items={[
                    [t('acme.domain'), domain],
                    ...(order.challenge_type === 'dns-01' ? [
                      copyRow(t('acme.dnsRecordName'), data.dns_txt_name || data.record_name, undefined, { long: true }),
                      copyRow(t('acme.dnsRecordValue'), data.dns_txt_value || data.record_value, undefined, { long: true }),
                    ] : []),
                    ...(order.challenge_type === 'http-01' && data.token && data.key_authorization ? [
                      copyRow(t('acme.http01Url'), http01Url(domain, data), 'url'),
                      copyRow(t('acme.http01FileContent'), data.key_authorization, undefined, { long: true }),
                    ] : []),
                  ]} />
                  {order.challenge_type === 'http-01' && data.token && data.key_authorization && (
                    <div className="copy-url">
                      <Btn icon="download" onClick={() => downloadBlob(new Blob([data.key_authorization], { type: 'application/octet-stream' }), data.token)}>{t('acme.http01DownloadFile')}</Btn>
                    </div>
                  )}
                </div>
              ))}
            </Section>
          )}
          {order.certificate_id && (
            <Section title={t('acme.certificateActions')}>
              <div className="copy-url">
                <Btn icon="download" onClick={() => onDownloadCert(order, 'pem', false)}>{t('acme.downloadCert')}</Btn>{' '}
                <Btn icon="key" onClick={() => onDownloadCert(order, 'pem', true)}>{t('acme.downloadWithKey')}</Btn>
              </div>
            </Section>
          )}
        </div>
      </DockBody>
    </Dock>
  )
}
