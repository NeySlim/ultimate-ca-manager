/**
 * The choice of the DNS provider for the ticked orders of the ACME client: the enabled providers
 * (the manual one included), then the confirmation naming the orders.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Btn } from '../../components/atelier'
import { Select } from '../../components/atelier/Form'
import { BulkItemList } from '../../components/bulk/BulkDialogs'

export default function ChangeDnsProviderDialog({ items, providers, loading = false, onConfirm, onClose }) {
  const { t } = useTranslation()
  const [providerId, setProviderId] = useState('')
  const options = providers.filter((p) => p.enabled !== false).map((p) => ({ value: String(p.id), label: p.name }))
  return (
    <AtelierDialog title={t('acme.changeDnsProvider')} size="narrow" onClose={onClose} testId="change-dns-provider">
      <p>{t('acme.changeDnsProviderConfirm')}</p>
      <BulkItemList items={items} />
      <Select id="bulk-dns-provider" label={t('acme.provider')} value={providerId} options={options} onChange={setProviderId}
        placeholder={t('acme.chooseDnsProvider')} />
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" disabled={loading || undefined} onClick={onClose}>{t('common.cancel')}</button>
        <Btn tone="primary" disabled={!providerId || loading || undefined} onClick={() => onConfirm(Number(providerId))}>{t('acme.changeDnsProvider')}</Btn>
      </div>
    </AtelierDialog>
  )
}
