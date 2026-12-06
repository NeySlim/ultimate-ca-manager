/**
 * The CA option short_lived_revocation (decision D3, #477): off, a certificate of 7 days or less
 * this CA issues carries noRevAvail (RFC 9608) without CRL or OCSP pointer; on, it keeps both.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FactRow, RowAction } from '../atelier/Detail'
import { casService } from '../../services'
import { useNotification } from '../../contexts/NotificationContext'

export function ShortLivedRevocationField({ ca, canWrite = false, onChanged }) {
  const { t } = useTranslation()
  const kept = !!ca.short_lived_revocation
  return (
    <FactRow product label={t('cas.shortLivedRevocation')} help={t('cas.shortLivedRevocationHelp')}
      state={[kept ? 'good' : 'muted', t(kept ? 'cas.shortLivedRevocationOn' : 'cas.shortLivedRevocationOff')]}
      action={canWrite ? <ShortLivedRevocationSwitch ca={ca} kept={kept} onChanged={onChanged} /> : null} />
  )
}

function ShortLivedRevocationSwitch({ ca, kept, onChanged }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const [saving, setSaving] = useState(false)

  const handleSwitch = async () => {
    setSaving(true)
    try {
      const res = await casService.update(ca.id, { shortLivedRevocation: !kept })
      const updated = res?.data || res
      showSuccess(t('cas.shortLivedRevocationChanged'))
      if (updated?.id) onChanged?.(updated)
      window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'ca' } }))
    } catch (err) {
      showError(err?.message || t('cas.shortLivedRevocationChangeFailed'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <RowAction onClick={handleSwitch} disabled={saving}>
      {t(kept ? 'cas.dropShortLivedRevocation' : 'cas.keepShortLivedRevocation')}
    </RowAction>
  )
}
