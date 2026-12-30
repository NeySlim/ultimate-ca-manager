/**
 * Another key for an order whose CSR the CA refused: a key type, or another CSR when the order was
 * placed with one. The same order is then finalized, its validations are not asked again.
 */
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Btn } from '../../components/atelier'
import { Select, Textarea } from '../../components/atelier/Form'
import { ACME_CLIENT_LABELS, groupedOptions, listAlgorithms } from '../../lib/keyAlgorithms'
import { useKeyPlatform } from '../../lib/policyAlgorithms'
import { useInFlight } from '../../hooks/useInFlight'
import PublicCaKeyNotice from './PublicCaKeyNotice'

export default function ChangeOrderKeyDialog({ order, name, onSubmit, onClose }) {
  const { t } = useTranslation()
  const platform = useKeyPlatform()
  const options = useMemo(() => listAlgorithms({ labels: ACME_CLIENT_LABELS, ...platform }), [platform])
  const [keyType, setKeyType] = useState('')
  const [csr, setCsr] = useState('')
  const [busy, run] = useInFlight()
  const external = order.key_source === 'csr'
  const body = external ? { csr_pem: csr.trim() } : { key_type: keyType }
  const ready = external ? csr.trim() : keyType
  return (
    <AtelierDialog title={t(external ? 'acme.provideAnotherCsr' : 'acme.chooseAnotherKey')} size="narrow" onClose={onClose} testId="change-order-key">
      <div className="form-fields">
        <p className="field full">{t('acme.changeKeyDesc', { name })}</p>
        {external ? (
          <Textarea id="change-order-csr" label={t('acme.csrPem')} full mono rows={8} spellCheck={false} value={csr} onChange={(e) => setCsr(e.target.value)}
            placeholder="-----BEGIN CERTIFICATE REQUEST-----" />
        ) : (
          <Select id="change-order-key-type" label={t('acme.keyType')} full value={keyType} onChange={setKeyType} placeholder={t('acme.chooseKeyType')}
            options={groupedOptions(options, t)} helperText={t('acme.changeKeyRenewals')} after={<PublicCaKeyNotice label={keyType} />} />
        )}
      </div>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" disabled={busy || undefined} onClick={onClose}>{t('common.cancel')}</button>
        <Btn tone="primary" icon="send" disabled={!ready || busy || undefined} aria-busy={busy || undefined} onClick={() => run(() => onSubmit(body))}>{t('acme.sendToCa')}</Btn>
      </div>
    </AtelierDialog>
  )
}
