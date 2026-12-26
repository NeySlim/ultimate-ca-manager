import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn } from '../../components/atelier'
import { Input } from '../../components/atelier/Form'
import { useNotification } from '../../contexts'
import { settingsService } from '../../services'
import SettingsFold from '../../components/settings/SettingsFold'

/** The /metrics endpoint: on while a token is stored; its own route stores it, at once. */
export default function MetricsSettings({ enabled, writable, onStored }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showConfirm } = useNotification()
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)

  const generate = () => setToken(Array.from(crypto.getRandomValues(new Uint8Array(24)), (b) => b.toString(16).padStart(2, '0')).join(''))
  const store = async (value, on) => {
    setBusy(true)
    try {
      await settingsService.updateBulk({ metrics_token: value })
      onStored({ metrics_enabled: on })
      setToken('')
      showSuccess(t(on ? 'settings.metrics.enabled' : 'settings.metrics.disabled'))
    } catch (e) {
      showError(e.message || t('messages.errors.updateFailed.settings'))
    } finally { setBusy(false) }
  }
  const disable = async () => {
    const title = t('settings.metrics.disableTitle')
    if (await showConfirm(t('settings.metrics.disableConfirm'), { title, confirmText: t('settings.metrics.disable'), variant: 'danger' })) store('__disable__', false)
  }
  return (
    <SettingsFold title={t('settings.metrics.title')} state={enabled ? ['good', t('common.enabled')] : ['muted', t('common.disabled')]}>
      <Input id="set-metrics_token" full label={t('settings.metrics.token')} value={token} disabled={!writable}
        onChange={(e) => setToken(e.target.value)} hint={t('settings.metrics.tokenHelper')}
        placeholder={t(enabled ? 'settings.metrics.tokenRotatePlaceholder' : 'settings.metrics.tokenPlaceholder')} />
      {writable && (
        <div className="settings-actions">
          <Btn icon="refresh" write onClick={generate}>{t('settings.metrics.generate')}</Btn>
          <Btn icon="check" write onClick={() => store(token, true)} disabled={busy || !token}>{t(enabled ? 'settings.metrics.rotate' : 'settings.metrics.enable')}</Btn>
          {enabled && <Btn tone="danger" onClick={disable} disabled={busy}>{t('settings.metrics.disable')}</Btn>}
        </div>
      )}
    </SettingsFold>
  )
}
