/**
 * The dock of an order of the ACME client: domains, order facts, the pending challenge (the TXT
 * record, or the HTTP-01 URL and file), the error, and every action the order allows (verify,
 * check, finalize, view, download, renew, automatic renewal, delete); its key, its certificate, the
 * CSR sent, and another key once the CA refused that CSR.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Select } from '../../components/atelier/Form'
import { ActionMenu, Btn, Dock, DockBody, Section, Facts, Icon, Pill } from '../../components/atelier'
import { useClipboard } from '../../hooks/useClipboard'
import { downloadBlob } from '../../lib/utils'
import { dateTimeOf } from '../admin/adminDates'
import { Notice } from '../protocols/atelierParts'
import { copyRow, fact } from '../../components/atelier/facts'
import { http01Url } from '../protocols/protocolStates'
import { keyTypeName } from '../../lib/keyAlgorithms'
import { environmentLabel } from './environmentLabel'
import { isCsrRefused, makesKeyLater, orderState } from './orderState'
import OrderCertificate from './OrderCertificate'
import OrderCsr from './OrderCsr'
import { useOrderCsr } from './useOrderCsr'
import { zoneRecords } from './zoneRecords'
import ChangeOrderKeyDialog from './ChangeOrderKeyDialog'

export const MANUAL_DNS = 'manual'
/** Whether the operator creates the TXT record of *order*: no provider, or the one that writes nothing. */
export const writtenByHand = (order, dnsProviders = []) => order.challenge_type === 'dns-01' && !order.is_proxy_order
  && (order.dns_provider_id == null || dnsProviders.find((p) => p.id === order.dns_provider_id)?.provider_type === 'manual')
const KEY_ORIGINS = { generate: 'acme.keyOriginGenerate', reuse: 'acme.keyOriginReuse', csr: 'acme.keyOriginCsr' }
const problemName = (type) => String(type || '').replace('urn:ietf:params:acme:error:', '')

export default function OrderDetailPanel({ order, onClose, onDownloadCert, onViewCertificate, onRenewCertificate, onVerifyChallenge, onCheckOrderStatus,
  onFinalizeOrder, onDeleteOrder, onToggleRenewal, dnsProviders = [], onChangeDnsProvider, readOrder, onChangeKey, defaultKeyType, canWrite = false, canDelete = false, canExportKey = false, certificate = null }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const name = order.primary_domain || order.domains?.[0] || t('common.unknown')
  const status = String(order.status || '').toLowerCase()
  const proxy = order.is_proxy_order
  const pill = <Pill {...orderState(t, order)} />
  // Same states as the API: a finished order, or a valid one that holds its certificate
  const settled = ['issued', 'invalid', 'expired'].includes(status) || (status === 'valid' && !!order.certificate_id)
  const canChangeProvider = canWrite && settled && !proxy && !order.opened_by_renewal && order.challenge_type === 'dns-01' && !!onChangeDnsProvider
  // 'manual' stands for a null dns_provider_id: an order placed with manual DNS has no provider row
  const providerOptions = [{ value: MANUAL_DNS, label: t('acme.manualDns') }, ...dnsProviders
    .filter((p) => p.enabled !== false || p.id === order.dns_provider_id).map((p) => ({ value: String(p.id), label: p.name }))]
  const byHand = writtenByHand(order, dnsProviders)
  const { copy, isCopied } = useClipboard()
  const zone = byHand ? zoneRecords(order.challenges) : ''
  const csr = useOrderCsr(order.id, readOrder, [order.status, order.order_url, order.error_message, order.key_type].join('|'))
  const keyType = keyTypeName(order.key_type || csr?.key_type)
  const origin = t(proxy ? 'acme.keyOriginClient' : KEY_ORIGINS[order.key_source] || KEY_ORIGINS.generate)
  // After a refused CSR another key is chosen, or the same request sent again when the key may not be the reason
  const refusal = isCsrRefused(order) ? order.finalize_problem : null
  const changeable = Boolean(order.can_change_key && canWrite && onChangeKey)
  const [choosing, setChoosing] = useState(false)
  const issued = status === 'issued' || (status === 'valid' && (order.certificate_id || order.error_message))

  return (
    <Dock label={t('atelier.detailOf', { name: t('acme.letsEncryptOrders') })} tabsLabel={t('atelier.openItem')} activeKey={order.id}
      tabs={[{ key: order.id, title: name, icon: 'refresh' }]} onClose={onClose} pem>
      <DockBody icon="refresh" title={name} badge={pill} section="order" onSection={() => {}}
        sectionsLabel={t('atelier.sectionsOf', { name })} sections={[['order', t('acme.orderInfo')]]}
        actions={<>
          {!proxy && canWrite && ['pending', 'processing'].includes(status) && <Btn tone="primary" icon="send" id="acme-order-verify" onClick={() => onVerifyChallenge(order)}>{t(byHand ? 'acme.recordAdded' : 'acme.verifyChallenge')}</Btn>}
          {!proxy && canWrite && ['validating', 'error'].includes(status) && <Btn icon="search" onClick={() => onCheckOrderStatus(order)}>{t('acme.checkStatus')}</Btn>}
          {!proxy && canWrite && status === 'validating' && <Btn icon="send" onClick={() => onVerifyChallenge(order)}>{t('acme.retryVerification')}</Btn>}
          {changeable && <Btn tone="primary" icon="key" id="acme-order-change-key" onClick={() => setChoosing(true)}>{t(order.key_source === 'csr' ? 'acme.provideAnotherCsr' : 'acme.chooseAnotherKey')}</Btn>}
          {changeable && order.can_send_again && <Btn icon="send" id="acme-order-send-again" onClick={() => (order.certificate_id ? onRenewCertificate : onFinalizeOrder)(order)}>{t('acme.sendSameRequest')}</Btn>}
          {!proxy && !refusal && canWrite && ['ready', 'processing'].includes(status) && <Btn icon="check" onClick={() => onFinalizeOrder(order)}>{t('acme.finalize')}</Btn>}
          {order.certificate_id && <Btn icon="eye" onClick={() => onViewCertificate(order)}>{t('common.viewCertificate')}</Btn>}
          {!proxy && !refusal && canWrite && issued && <Btn icon="refresh" write onClick={() => onRenewCertificate(order)}>{t('acme.renewNow')}</Btn>}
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
              keyType ? { label: t('acme.orderKey'), value: keyType, sub: origin } : [t('acme.orderKey'), origin],
              [t('atelier.state'), pill],
              fact(t('common.created'), dateTimeOf(order.created_at, locale)),
              order.expires_at && [t('common.expires'), dateTimeOf(order.expires_at, locale)],
              order.renewal_failures > 0 && {
                label: t('acme.renewalFailuresLabel'), value: t('acme.renewalFailures', { count: order.renewal_failures }),
                sub: order.last_error_at ? t('acme.renewalLastFailure', { date: dateTimeOf(order.last_error_at, locale) }) : undefined,
              },
            ]} />
            {refusal && (
              <div className="notice bad" role="alert" data-testid="csr-refused">
                <Icon name="warning" />
                <span>
                  <strong>{t(refusal.key_type ? 'acme.csrRefusedKey' : 'acme.csrRefused', { key: keyTypeName(refusal.key_type) })}</strong>{' '}
                  {refusal.detail} <span className="mono">({problemName(refusal.type)})</span>
                  {!proxy && <><br />{t(order.can_change_key ? (order.certificate_id ? 'acme.csrRefusedRenew' : 'acme.csrRefusedChange') : order.opened_by_renewal ? 'acme.csrRefusedRenewal' : 'acme.csrRefusedOver')}</>}
                  {order.can_send_again && order.certificate_id && order.renewal_enabled !== false && <>{' '}{t('acme.csrRefusedDaily')}</>}
                </span>
              </div>
            )}
            {order.error_message && !refusal && <Notice tone="bad" role="alert">{order.error_message}</Notice>}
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
              {zone && (
                <div className="row-actions">
                  <Btn icon={isCopied('zone') ? 'check' : 'copy'} id="acme-copy-zone" onClick={() => copy(zone, 'zone')}>{t(isCopied('zone') ? 'common.copied' : 'acme.copyZoneRecords')}</Btn>
                </div>
              )}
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
          {order.certificate_id && <OrderCertificate key={order.certificate_id} order={order} certificate={certificate} canExportKey={canExportKey} onDownloadCert={onDownloadCert} />}
          <OrderCsr csr={csr} name={name} madeLater={csr === null && makesKeyLater(order)} />
        </div>
        {choosing && <ChangeOrderKeyDialog order={order} name={name} defaultKeyType={defaultKeyType} onClose={() => setChoosing(false)}
          onSubmit={async (body) => { if (await onChangeKey(order, body)) setChoosing(false) }} />}
      </DockBody>
    </Dock>
  )
}
