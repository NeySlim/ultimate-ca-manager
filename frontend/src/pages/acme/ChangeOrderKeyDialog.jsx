/**
 * Another key for an order whose CSR the CA refused: a key type, or another CSR when the order was
 * placed with one. The same order is then finalized, its validations are not asked again. `onSubmit`
 * closes the dialog once the CA took the request: after a refusal the choice and the CSR pasted stay.
 */
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Btn } from '../../components/atelier'
import { Select, Textarea } from '../../components/atelier/Form'
import { ACME_CLIENT_LABELS, groupedOptions, isBrainpool, isPostQuantum, listAlgorithms } from '../../lib/keyAlgorithms'
import { useKeyPlatform } from '../../lib/policyAlgorithms'
import { useInFlight } from '../../hooks/useInFlight'
import PublicCaKeyNotice from './PublicCaKeyNotice'

/** The type the dialog opens on: the default of the settings, unless it was refused or public CAs generally refuse it. */
function proposedType(options, refused, byDefault) {
  const fits = (label) => label !== refused && !isBrainpool(label) && !isPostQuantum(label) && options.some((o) => o.label === label)
  return [byDefault, 'EC-P384', 'EC-P256', 'RSA-2048'].find(fits) || ''
}

export default function ChangeOrderKeyDialog({ order, name, defaultKeyType, onSubmit, onClose }) {
  const { t } = useTranslation()
  const platform = useKeyPlatform()
  const options = useMemo(() => listAlgorithms({ labels: ACME_CLIENT_LABELS, ...platform }), [platform])
  const [chosen, setChosen] = useState(null)
  // FIPS mode, known later, can withdraw the type chosen: what is shown is what is sent
  const kept = options.some((o) => o.label === chosen) ? chosen : null
  const keyType = kept ?? proposedType(options, order.finalize_problem?.key_type || order.key_type, defaultKeyType)
  const [csr, setCsr] = useState('')
  const [busy, run] = useInFlight()
  const external = order.key_source === 'csr'
  const body = external ? { csr_pem: csr.trim() } : { key_type: keyType }
  const ready = external ? csr.trim() : keyType
  return (
    <AtelierDialog title={t(external ? 'acme.provideAnotherCsr' : 'acme.chooseAnotherKey')} size="narrow" onClose={onClose} testId="change-order-key">
      <div className="form-fields">
        <p className="field full">{t('acme.changeKeyDesc', { name })}</p>
        {order.key_source === 'reuse' && <p className="field full">{t('acme.changeKeyReuse')}</p>}
        {external ? (
          <Textarea id="change-order-csr" label={t('acme.csrPem')} full mono rows={8} spellCheck={false} value={csr} onChange={(e) => setCsr(e.target.value)}
            placeholder="-----BEGIN CERTIFICATE REQUEST-----" />
        ) : (
          <Select id="change-order-key-type" label={t('acme.keyType')} full value={keyType} onChange={setChosen}
            options={groupedOptions(options, t)} helperText={t('acme.changeKeyRenewals')} after={<PublicCaKeyNotice label={keyType} />} />
        )}
      </div>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" disabled={busy || undefined} onClick={onClose}>{t('common.cancel')}</button>
        <Btn tone="primary" icon="send" disabled={!ready || busy || undefined} aria-busy={busy || undefined} onClick={() => { setChosen(keyType); run(() => onSubmit(body)) }}>{t('acme.sendToCa')}</Btn>
      </div>
    </AtelierDialog>
  )
}
