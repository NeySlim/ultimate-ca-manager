/** The orders of the ACME client and what can be done of one: verify, finalize, renew, download, delete. */
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { useDockSelection } from '../../../components/atelier/useDockParam'
import { useNotification } from '../../../contexts'
import { usePermission } from '../../../hooks'
import { warnChainGap } from '../../../lib/chainGap'
import { downloadBlob } from '../../../lib/utils'
import { acmeService, certificatesService } from '../../../services'
import LetsEncryptOrdersTab from '../LetsEncryptOrdersTab'
import { useServiceActions } from '../../protocols/useServiceActions'
import { useCanExportOrderKey } from '../useCanExportOrderKey'
import { useOrderCertificate } from '../useOrderCertificate'
import { useLinkedOrder } from '../useLinkedOrder'
import { isCsrRefused } from '../orderState'

// UCM reads the challenge itself first: a check that fails upstream burns the order
const GATES = [['dns_not_ready', 'acme.dnsNotReady'], ['http_not_ready', 'acme.http01NotReady']]
const readOrder = (id) => acmeService.getClientOrder(id).then((answer) => answer?.data)
const POLLED = ['processing', 'validating']

export default function OrdersView({ data, empty }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning, showConfirm } = useNotification()
  const { canWrite, canDelete } = usePermission()
  const navigate = useNavigate()
  const { orders, partial, providers, settings, loading, reload, setOrder } = data
  const { selected, select } = useDockSelection(orders, { ready: !loading })
  const certificate = useOrderCertificate(selected)
  const canExportKey = useCanExportOrderKey(certificate)
  const { run, confirmed } = useServiceActions(reload)
  useLinkedOrder({ read: acmeService.getClientOrder, failing: (o) => o.renewal_failures > 0 || o.status === 'error' || isCsrRefused(o), onOrder: select })

  // An order UCM validates in the background is followed until it ends
  const id = selected?.id
  const status = selected?.status
  useEffect(() => {
    if (!id || !POLLED.includes(status)) return undefined
    let live = true
    const timer = setInterval(async () => {
      try {
        const { data: now = {} } = await acmeService.checkOrderStatus(id)
        if (!live) return
        if (now.order) { select(now.order); setOrder(now.order) }
        if (now.status === 'issued') { showSuccess(t('acme.orderFinalized')); reload() }
        if (now.status === 'invalid') { showError(now.order?.error_message || t('acme.orderInvalid')); reload() }
      } catch { /* a network blip: the next turn asks again */ }
    }, 4000)
    return () => { live = false; clearInterval(timer) }
  }, [id, status]) // eslint-disable-line react-hooks/exhaustive-deps

  const verify = async (order, force = false) => {
    try {
      const result = await acmeService.verifyChallenge(order.id, null, force)
      const answer = result.data || {}
      const gate = GATES.find(([flag]) => answer[flag])
      if (gate) {
        const domains = (answer.missing || []).join(', ') || '?'
        const go = await showConfirm(t(`${gate[1]}ConfirmDesc`, { domains }), { title: t(`${gate[1]}Title`), confirmText: t('acme.forceVerify'), variant: 'primary' })
        if (go) return verify(order, true)
        showWarning(t(`${gate[1]}Warning`, { domains }))
        return undefined
      }
      if (answer.order?.status === 'pending') showWarning(result.message || t('acme.challengeVerificationFailed'))
      else showSuccess(t(answer.order?.status === 'ready' ? 'acme.challengeValidated' : 'acme.challengeVerificationStarted'))
      reload()
    } catch (error) {
      showError(error.message || t('acme.challengeVerificationFailed'))
    }
    return undefined
  }
  const check = async (order) => {
    const answer = await run(() => acmeService.checkOrderStatus(order.id), null, 'acme.statusCheckFailed')
    if (!answer) return
    const now = answer.data?.status
    const { status: here, error_message: why } = answer.data?.order || {}
    if (now === 'ready') showSuccess(t('acme.orderReady'))
    else if (now === 'valid' || now === 'issued') showSuccess(t('acme.orderFinalized'))
    else if (now === 'invalid' || here === 'invalid') showError(why || t('acme.orderInvalid'))
    else if (here === 'error' && why) showWarning(why)
    else showWarning(t('acme.orderStillProcessing'))
  }
  const remove = async (order) => {
    const words = [t('acme.deleteOrderConfirmDesc', { domain: order.primary_domain || order.domains?.[0] }), order.holds_sent_key && t('acme.deleteOrderHoldsKey')]
    if (!await confirmed(words.filter(Boolean).join(' '), t('acme.deleteOrderConfirm'))) return
    if (await run(() => acmeService.deleteOrder(order.id), 'acme.orderDeleted', 'common.deleteFailed') && selected?.id === order.id) select(null)
  }
  const download = async (order, format = 'pem', includeKey = false) => {
    if (!order.certificate_id) { showError(t('acme.noCertificateYet')); return }
    try {
      const response = await certificatesService.export(order.certificate_id, format, { includeKey, includeChain: true })
      downloadBlob(new Blob([response], { type: 'application/x-pem-file' }), `${order.primary_domain || 'certificate'}${includeKey ? '-with-key' : ''}.${format}`)
      showSuccess(t('acme.certificateDownloaded'))
      warnChainGap(response, t, showWarning)
    } catch (error) {
      showError(error.message || t('acme.downloadFailed'))
    }
  }
  // A refusal is written on the order: read again, whatever the answer
  const settle = async (order, call, done, failed) => {
    const answer = await run(call, done, failed, { anyway: true })
    const now = await readOrder(order.id).catch(() => null)
    if (now) { select(now); setOrder(now) }
    return answer
  }
  const finalize = (o, newKey) => settle(o, () => acmeService.finalizeOrder(o.id, newKey), 'acme.orderFinalized', 'acme.orderFinalizationFailed')
  const renew = (o, newKey) => settle(o, () => acmeService.renewOrder(o.id, newKey), 'acme.renewalStarted', 'acme.renewalFailed')
  // The refused CSR was the order's own, or its renewal's once it holds a certificate
  const changeKey = (o, newKey) => (o.certificate_id || o.status === 'issued' ? renew : finalize)(o, newKey)
  const update = (order, patch, done) => run(() => acmeService.updateOrder(order.id, patch), done, 'messages.errors.updateFailed.generic')

  return (
    <LetsEncryptOrdersTab clientOrders={orders} partial={partial} loading={loading} empty={empty} selectedClientOrder={selected} onSelectOrder={select} onRefresh={reload}
      onCheckOrderStatus={check} onVerifyChallenge={verify} onFinalizeOrder={(o) => finalize(o)} readOrder={readOrder} onChangeKey={changeKey} defaultKeyType={settings?.key_type}
      onViewCertificate={(o) => (o.certificate_id ? navigate(`/certificates?item=${o.certificate_id}`) : showError(t('acme.noCertificateYet')))}
      onDownloadCertificate={download} onDeleteOrder={remove}
      onRenewCertificate={(o) => renew(o)}
      onToggleRenewal={(o, on) => update(o, { renewal_enabled: on }, 'acme.orderRenewalUpdated')}
      dnsProviders={providers} onChangeDnsProvider={(o, providerId) => update(o, { dns_provider_id: providerId }, 'acme.orderDnsProviderUpdated')}
      canDelete={canDelete('acme')} canWrite={canWrite('acme')}
      canExportKey={canExportKey} certificate={certificate} />
  )
}
