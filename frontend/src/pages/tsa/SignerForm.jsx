/** Has UCM issue a certificate made to sign time-stamps; the server selects it when it can sign. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../../components/atelier'
import { FormModal, Input, Select } from '../../components/atelier/Form'
import { ValidityDaysHint } from '../../components/atelier/ValidityDaysHint'
import { BrainpoolNotice } from '../../components/BrainpoolNotice'
import { pickOrToggle, withHiddenCas } from '../../components/cas/hiddenCasOption'
import { useNotification } from '../../contexts'
import { hiddenFromIssuance, listedForIssuance, pickerCas, unlistedPickerCas, withLevels } from '../../lib/caSelection'
import { dnLabel } from '../../lib/dnLabel'
import { validityHintId } from '../../lib/duration'
import { TSA_LABELS, findAlgorithm, groupedOptions, listAlgorithms } from '../../lib/keyAlgorithms'
import { useKeyPlatform } from '../../lib/policyAlgorithms'
import { tsaService } from '../../services'

// The request names its key as the issue API does: the registry row's `issue` pair
function signerKey(label) {
  const [key_type, key_size] = findAlgorithm(label)?.issue || [label]
  return { key_type, key_size }
}

export default function SignerForm({ cas, caRefid, onClose, onIssued }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const platform = useKeyPlatform()
  const [form, setForm] = useState({ ca_refid: caRefid || (cas[0]?.refid ?? ''), cn: 'UCM Timestamping Authority', validity_days: 397, key_type: TSA_LABELS[0] })
  const [showHidden, setShowHidden] = useState(false)
  const [issuing, setIssuing] = useState(false)

  // The policy answer can withdraw the key picked before it: what is shown is what is sent
  const keys = listAlgorithms({ labels: TSA_LABELS, generate: true, ...platform })
  const keyType = keys.some((k) => k.label === form.key_type) ? form.key_type : keys[0]?.label ?? TSA_LABELS[0]

  const issue = async () => {
    setIssuing(true)
    try {
      const res = await tsaService.issueSignerCertificate({
        ca_refid: form.ca_refid || undefined, cn: form.cn || undefined,
        // Whatever was typed (0 included) goes to the server, which refuses it
        validity_days: String(form.validity_days ?? '').trim() === '' ? undefined : Number(form.validity_days),
        ...signerKey(keyType),
      })
      showSuccess(t(res?.data?.selected ? 'tsa.signerGeneratedSelected' : 'tsa.signerGenerated'))
      onIssued()
    } catch (error) {
      showError(error.message || t('tsa.signerGenerateFailed'))
      setIssuing(false)
    }
  }

  return (
    <FormModal open onClose={onClose} title={t('tsa.signerGenerateTitle')}
      onSubmit={issue} submitLabel={t('tsa.signerGenerate')} loading={issuing}>
      <p className="notice"><Icon name="help" /><span>{t('tsa.signerGenerateModalDesc')}</span></p>
      <Select id="tsa-gen-ca" label={t('tsa.signingCA')} full
        options={withHiddenCas(
          withLevels(t, cas, listedForIssuance(pickerCas(cas, form.ca_refid), showHidden, form.ca_refid), (ca) => ca.name || ca.subject).map((ca) => ({ value: ca.refid || ca.id.toString(), label: ca.levelLabel })),
          { count: hiddenFromIssuance(pickerCas(cas, form.ca_refid), form.ca_refid), shown: showHidden, t })}
        value={form.ca_refid} onChange={pickOrToggle((val) => setForm({ ...form, ca_refid: val }), () => setShowHidden((v) => !v))}
        helperText={unlistedPickerCas(cas, form.ca_refid) > 0 ? t('cas.notListedForSigning', { count: unlistedPickerCas(cas, form.ca_refid) }) : undefined} />
      <Input id="tsa-gen-cn" label={dnLabel(t, 'commonName')} value={form.cn} onChange={(e) => setForm({ ...form, cn: e.target.value })} />
      <Input id="tsa-gen-days" label={t('tsa.signerGenerateValidity')} type="number" value={form.validity_days} onChange={(e) => setForm({ ...form, validity_days: e.target.value })}
        aria-describedby={validityHintId(form.validity_days, 'approx-tsa-gen-days')}
        after={<ValidityDaysHint id="approx-tsa-gen-days" days={form.validity_days} />} />
      <Select id="tsa-gen-key" label={t('tsa.signerGenerateKeyType')} full
        options={groupedOptions(keys, t, (k) => k.display)}
        value={keyType} onChange={(val) => setForm({ ...form, key_type: val })}
        after={<>
          <BrainpoolNotice atelier label={keyType} />
          {findAlgorithm(keyType)?.family === 'ML-DSA' && <small role="note">{t('tsa.signerMldsaVerifyNote')}</small>}
        </>} />
      <p className="small muted field full">{t('tsa.signerGenerateRenewalNote')}</p>
    </FormModal>
  )
}
