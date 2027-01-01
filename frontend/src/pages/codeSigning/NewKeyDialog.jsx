/** The API key of a CI: its name, its end, where it is used from; then the key, shown once, with the step to paste in the CI. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Btn, CommandBlock, FormModal, Input, Textarea } from '../../components/atelier'
import { NumberInput } from '../../components/atelier/Form'
import { useNotification } from '../../contexts'
import { useClipboard } from '../../hooks'
import { useAccountProof } from '../../hooks/useAccountProof'
import { ciStep } from '../../lib/codeSigning'
import { codeSigningService } from '../../services'
import { dateOf } from '../admin/adminDates'
import { Notice } from '../protocols/atelierParts'

const MAX_DAYS = 365
const networkList = (text) => text.split(/[\s,;]+/).filter(Boolean)

export function NewKeyDialog({ profile, onCreated, onClose }) {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const askProof = useAccountProof()
  const [name, setName] = useState('')
  const [days, setDays] = useState('90')
  const [networks, setNetworks] = useState('')
  const [tried, setTried] = useState(false)
  const [badNetworks, setBadNetworks] = useState(null)
  const [made, setMade] = useState(null)
  const count = Number(days)
  const wrong = {
    name: !name.trim() && t('account.apiKeyNameRequired'),
    days: !(Number.isInteger(count) && count >= 1 && count <= MAX_DAYS) && t('codeSigning.errors.days', { max: MAX_DAYS }),
  }

  const submit = async () => {
    setTried(true)
    if (wrong.name || wrong.days) return
    const proof = await askProof()
    if (!proof) return
    try {
      const { data } = await codeSigningService.createKey(profile.id, { name: name.trim(), expires_days: count, allowed_networks: networkList(networks), ...proof })
      setMade(data)
      onCreated()
    } catch (error) {
      if (error.data?.details?.field === 'allowed_networks') setBadNetworks(error.message)
      else showError(error.message || t('messages.errors.createFailed.generic'))
    }
  }

  if (made) return <KeyOnce made={made} profile={profile} onClose={onClose} />
  return (
    <FormModal open size="sm" onClose={onClose} title={t('codeSigning.newKeyTitle', { name: profile.name })} onSubmit={submit} submitLabel={t('account.createKey')} submitIcon="key"
      returnTo="code-signing-new-key" testId="code-signing-key-form">
      <Input id="cs-key-name" full label={t('account.apiKeyName')} value={name} maxLength={100} placeholder={t('codeSigning.keyExample')} data-autofocus=""
        error={(tried && wrong.name) || undefined} onChange={(e) => setName(e.target.value)} />
      <NumberInput id="cs-key-days" label={t('account.expiresInDays')} value={days} hint={t('codeSigning.daysHint', { max: MAX_DAYS })}
        error={(tried && wrong.days) || undefined} onChange={(e) => setDays(e.target.value)} />
      <Textarea id="cs-key-networks" mono rows={2} label={t('account.allowedNetworks')} value={networks} placeholder={t('account.allowedNetworksPlaceholder')}
        hint={t('account.allowedNetworksHint')} error={badNetworks || undefined} onChange={(e) => { setNetworks(e.target.value); setBadNetworks(null) }} />
    </FormModal>
  )
}

function KeyOnce({ made, profile, onClose }) {
  const { t, i18n } = useTranslation()
  const { copy } = useClipboard()
  const { showSuccess } = useNotification()
  const step = ciStep({ origin: window.location.origin, profile: profile.name, algorithm: profile.digest_algorithms[0], fileType: profile.file_types[0] })
  return (
    <AtelierDialog title={t('account.apiKeyCreatedTitle')} onClose={onClose} returnTo="code-signing-new-key" testId="code-signing-key-once">
      <Notice tone="warn">{t('codeSigning.keyOnce')}</Notice>
      <div className="form-fields">
        <Textarea id="cs-key-value" mono readOnly rows={2} label={made.name} value={made.key || ''}
          hint={t('codeSigning.keyUntil', { date: dateOf(made.expires_at, i18n?.language || 'en') })} hintMode="inline"
          after={<div><Btn icon="copy" id="cs-key-copy" onClick={async () => { if (await copy(made.key)) showSuccess(t('common.copied')) }}>{t('codeSigning.copyKey')}</Btn></div>} />
        <div className="field full">
          <span>{t('codeSigning.ciStep')}</span>
          <small>{t('codeSigning.ciStepHint')}</small>
          <CommandBlock text={step} label={t('codeSigning.ciStep')} testId="code-signing-ci-step" />
        </div>
      </div>
      <div className="modal-actions">
        <Btn tone="primary" write={false} icon="check" onClick={onClose}>{t('account.apiKeySavedDone')}</Btn>
      </div>
    </AtelierDialog>
  )
}
