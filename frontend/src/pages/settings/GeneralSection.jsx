import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn } from '../../components/atelier'
import { Input, NumberInput, Select, ToggleSwitch } from '../../components/atelier/Form'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { certificatesService } from '../../services'
import { certificateLabel } from '../../lib/utils'
import { fetchAllPages } from '../../lib/fetchAllPages'
import ServiceStatusWidget from './ServiceStatusWidget'
import PublicEndpointsPanel from './PublicEndpointsPanel'
import AdminLockLabel from './AdminLockLabel'
import MetricsSettings from './MetricsSettings'
import SettingsFold from '../../components/settings/SettingsFold'
import SettingsHistory from './SettingsHistory'
import { shownNumber, typedNumber } from './numberFields'

const TIMEZONES = [
  ['UTC', 'UTC (GMT+0)'], ['Europe/London', 'Europe/London (GMT+0/+1)'], ['Europe/Paris', 'Europe/Paris (GMT+1/+2)'],
  ['Europe/Berlin', 'Europe/Berlin (GMT+1/+2)'], ['Europe/Zurich', 'Europe/Zurich (GMT+1/+2)'], ['Europe/Brussels', 'Europe/Brussels (GMT+1/+2)'],
  ['Europe/Amsterdam', 'Europe/Amsterdam (GMT+1/+2)'], ['Europe/Rome', 'Europe/Rome (GMT+1/+2)'], ['Europe/Madrid', 'Europe/Madrid (GMT+1/+2)'],
  ['Europe/Helsinki', 'Europe/Helsinki (GMT+2/+3)'], ['Europe/Athens', 'Europe/Athens (GMT+2/+3)'], ['Europe/Moscow', 'Europe/Moscow (GMT+3)'],
  ['America/New_York', 'America/New York (GMT-5/-4)'], ['America/Chicago', 'America/Chicago (GMT-6/-5)'], ['America/Denver', 'America/Denver (GMT-7/-6)'],
  ['America/Los_Angeles', 'America/Los Angeles (GMT-8/-7)'], ['America/Toronto', 'America/Toronto (GMT-5/-4)'], ['America/Sao_Paulo', 'America/São Paulo (GMT-3)'],
  ['Asia/Dubai', 'Asia/Dubai (GMT+4)'], ['Asia/Kolkata', 'Asia/Kolkata (GMT+5:30)'], ['Asia/Shanghai', 'Asia/Shanghai (GMT+8)'],
  ['Asia/Tokyo', 'Asia/Tokyo (GMT+9)'], ['Asia/Seoul', 'Asia/Seoul (GMT+9)'], ['Asia/Singapore', 'Asia/Singapore (GMT+8)'],
  ['Australia/Sydney', 'Australia/Sydney (GMT+10/+11)'], ['Pacific/Auckland', 'Pacific/Auckland (GMT+12/+13)'],
].map(([value, label]) => ({ value, label }))

export default function GeneralSection({ settings, fieldErrors = {}, updateSetting, storeSetting, canWrite, hasPermission = () => false, savedVersion = 0 }) {
  const { t, i18n } = useTranslation()
  // The short and long samples in the reader's language, as the dates will read
  const sampleDate = (month) => {
    try { return new Intl.DateTimeFormat(i18n?.resolvedLanguage || i18n?.language, { year: 'numeric', month, day: 'numeric' }).format(new Date(2026, 0, 6)) } catch { return '' }
  }
  const [tlsCertOptions, setTlsCertOptions] = useState([])
  const [savedTlsCert, setSavedTlsCert] = useState(null)

  // The API drops these keys without admin:settings; the other fields still save.
  const adminLocked = !hasPermission('admin:settings')
  const lockedLabel = (key) => <AdminLockLabel text={t(key)} locked={adminLocked} mockup />
  // HTTP_PROTOCOL_PORT in the service environment sets the port: the value shown is the one bound
  const portPinned = settings.env_locked?.http_protocol_port_env === true
  // The ACME public vhost TLS selector loads its certificates when it is first used, not with the page
  const tlsCertLoad = useRef(null)
  const certOption = (c) => ({ value: String(c.id), label: `${certificateLabel(c) || c.refid} (#${c.id})` })
  const loadTlsCertOptions = () => {
    if (tlsCertLoad.current) return
    tlsCertLoad.current = fetchAllPages((query) => certificatesService.getAll({ ...query, has_private_key: true }))
      .then((all) => setTlsCertOptions(all.filter((c) => !c.revoked).map(certOption)))
      .catch(() => { tlsCertLoad.current = null })
  }
  // The saved choice is named by one certificate read, so the closed selector shows it
  const savedTlsCertId = settings.acme_public_tls_cert_id ? String(settings.acme_public_tls_cert_id) : ''
  useEffect(() => {
    if (!savedTlsCertId || tlsCertOptions.some((o) => o.value === savedTlsCertId)) return undefined
    let cancelled = false
    certificatesService.getById(savedTlsCertId)
      .then((res) => { if (!cancelled && res?.data) setSavedTlsCert(certOption(res.data)) })
      .catch(() => {})
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedTlsCertId])
  const tlsSelectOptions = [{ value: '', label: t('common.none') }, ...tlsCertOptions]
  if (savedTlsCertId && !tlsCertOptions.some((o) => o.value === savedTlsCertId)) {
    tlsSelectOptions.push(savedTlsCert?.value === savedTlsCertId ? savedTlsCert : { value: savedTlsCertId, label: `#${savedTlsCertId}` })
  }

  return (
    <>
      <SettingsGroup legend={t('settings.subtitle')}>
        <Input id="set-base_url" full label={lockedLabel('settings.baseUrl')} disabled={adminLocked} value={settings.base_url || ''}
          error={fieldErrors.base_url} onChange={(e) => updateSetting('base_url', e.target.value)}
          placeholder={t('settings.baseUrlPlaceholder')} hint={t('settings.baseUrlHelper')} />
        {!adminLocked && settings.base_url !== window.location.origin && (
          <div className="settings-actions">
            <Btn icon="globe" write onClick={() => updateSetting('base_url', window.location.origin)}>{t('settings.publicEndpoints.detectFromBrowser')}</Btn>
          </div>
        )}
      </SettingsGroup>
      <SettingsGroup legend={t('settings.datesTitle')}>
        <Select id="set-timezone" label={t('settings.timezone')} options={TIMEZONES} value={settings.timezone || 'UTC'}
          onChange={(val) => updateSetting('timezone', val)} />
        <Select id="set-date_format" label={t('settings.dateFormat')}
          options={[
            { value: 'short', label: `${t('settings.dateFormats.short')}, ${sampleDate('short')}` },
            { value: 'long', label: `${t('settings.dateFormats.long')}, ${sampleDate('long')}` },
            { value: 'iso', label: `${t('settings.dateFormats.iso')}, 2026-01-06` },
            { value: 'eu', label: `${t('settings.dateFormats.eu')}, 06/01/2026` },
            { value: 'us', label: `${t('settings.dateFormats.us')}, 01/06/2026` },
          ]}
          value={settings.date_format || 'short'} onChange={(val) => updateSetting('date_format', val)} />
        <ToggleSwitch id="set-show_time" checked={settings.show_time !== 'false' && settings.show_time !== false}
          onChange={(on) => updateSetting('show_time', on)} label={t('settings.showTime')} />
      </SettingsGroup>
      <SettingsFold title={t('settings.serviceFold')} grid={false} lazy><ServiceStatusWidget /></SettingsFold>
      <SettingsFold title={t('settings.protocolAddresses')}>
        <Input id="set-protocol_base_url" full label={lockedLabel('settings.protocolBaseUrl')} disabled={adminLocked}
          value={settings.protocol_base_url || ''} error={fieldErrors.protocol_base_url}
          onChange={(e) => updateSetting('protocol_base_url', e.target.value)} placeholder="http://admin.ucm.example.com:8080"
          hint={t('settings.protocolBaseUrlHelper')} />
        <NumberInput id="set-http_protocol_port" label={t('settings.httpProtocolPort')} disabled={portPinned}
          value={shownNumber(settings.http_protocol_port ?? 8080)} placeholder="8080"
          onChange={(e) => updateSetting('http_protocol_port', Math.min(65535, Math.max(0, parseInt(e.target.value, 10) || 0)))}
          hint={portPinned ? t('settings.httpProtocolPortEnvLocked') : t('settings.httpProtocolPortHelper')} />
        <Input id="set-acme_public_vhost" label={lockedLabel('settings.acmePublicVhost')} disabled={adminLocked}
          value={settings.acme_public_vhost || ''} onChange={(e) => updateSetting('acme_public_vhost', e.target.value)}
          placeholder="acme.ucm.example.com" hint={t('settings.acmePublicVhostHelper')} />
        <NumberInput id="set-acme_public_port" label={lockedLabel('settings.acmePublicPort')} disabled={adminLocked}
          value={shownNumber(settings.acme_public_port ?? 443)} error={fieldErrors.acme_public_port}
          onChange={(e) => updateSetting('acme_public_port', typedNumber(e))} hint={t('settings.acmePublicPortHelper')} />
        <Select id="set-acme_public_tls_cert_id" label={lockedLabel('settings.acmePublicTlsCertId')} disabled={adminLocked}
          value={savedTlsCertId} onFocus={loadTlsCertOptions} onMouseDown={loadTlsCertOptions}
          onChange={(val) => updateSetting('acme_public_tls_cert_id', val || '')}
          options={tlsSelectOptions} hint={t('settings.acmePublicTlsCertIdHelper')} />
      </SettingsFold>
      <SettingsFold title={t('settings.publicEndpoints.title')} hint={t('settings.publicEndpoints.subtitle')} grid={false} lazy>
        <PublicEndpointsPanel refreshKey={savedVersion} />
      </SettingsFold>
      <MetricsSettings enabled={Boolean(settings.metrics_enabled)} writable={canWrite('settings')} onStored={storeSetting} />
      {hasPermission('read:audit') && (
        <SettingsFold title={t('settings.historyTitle')} grid={false} lazy><SettingsHistory key={savedVersion} /></SettingsFold>
      )}
    </>
  )
}
