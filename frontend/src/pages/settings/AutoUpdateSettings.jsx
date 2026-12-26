/**
 * AutoUpdateSettings — scheduled update check channel + opt-in unattended
 * install (#301).
 */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Select, ToggleSwitch } from '../../components/atelier/Form'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { apiClient } from '../../services'
import SectionWait from './SectionWait'
import { changedBody, changedKeys, useSavePart } from '../../hooks/useSaveParts'

const HOUR_OPTIONS = Array.from({ length: 24 }, (_, h) => ({
  value: h,
  label: `${String(h).padStart(2, '0')}:00`,
}))

const FIELDS = { channel: 'update_channel', autoInstall: 'update_auto_install', hour: 'update_hour', popupEnabled: 'update_popup' }

const bodyOf = (d) => ({ channel: d.channel, auto_install: d.autoInstall, hour: d.hour, popup_enabled: d.popupEnabled })

export default function AutoUpdateSettings() {
  const { t } = useTranslation()
  const [canAutoUpdate, setCanAutoUpdate] = useState(true)
  const [draft, setDraft] = useState(null)
  const [saved, setSaved] = useState(null)

  const [error, setError] = useState(null)
  const load = useCallback(async () => {
    setError(null)
    try {
      const response = await apiClient.get('/system/updates/settings')
      const data = response?.data || response || {}
      const read = {
        channel: data.channel || 'stable', autoInstall: !!data.auto_install,
        hour: Number.isInteger(data.hour) ? data.hour : 3, popupEnabled: !!data.popup_enabled,
      }
      setCanAutoUpdate(data.can_auto_update !== false)
      setSaved(read)
      setDraft(read)
    } catch (e) { setError(e) }
  }, [])
  useEffect(() => { load() }, [load])

  useSavePart('updates', {
    changed: draft ? changedKeys(draft, saved, Object.keys(FIELDS)).map((k) => FIELDS[k]) : [],
    save: async () => {
      try {
        await apiClient.patch('/system/updates/settings', changedBody(bodyOf(draft), bodyOf(saved)))
        setSaved(draft)
        return { ok: true }
      } catch (err) { return { ok: false, message: err?.message || t('settings.autoUpdateSaveFailed') } }
    },
    reset: () => setDraft(saved),
  })
  if (!draft) return error && <SectionWait id="updates" error={error} onRetry={load} />
  const { channel, autoInstall, hour, popupEnabled } = draft
  const set = (key) => (value) => setDraft((d) => ({ ...d, [key]: value }))

  return (
    <SettingsGroup legend={t('settings.autoUpdateTitle')} hint={t('settings.autoUpdateDesc')}>
      <Select id="set-update_channel" label={t('settings.autoUpdateChannel')} value={channel} onChange={set('channel')}
        options={[
          { value: 'stable', label: t('settings.autoUpdateChannelStable') },
          { value: 'rc', label: t('settings.autoUpdateChannelRc') },
        ]} />
      {autoInstall && canAutoUpdate && (
        <Select id="set-update_hour" short label={t('settings.autoUpdateHour')} value={hour} onChange={(val) => set('hour')(Number(val))} options={HOUR_OPTIONS} />
      )}
      <ToggleSwitch id="set-update_auto_install" checked={autoInstall} onChange={set('autoInstall')} label={t('settings.autoUpdateEnable')}
        description={canAutoUpdate ? t('settings.autoUpdateEnableDesc') : t('settings.autoUpdateDockerHint')} disabled={!canAutoUpdate} />
      <ToggleSwitch id="set-update_popup" checked={popupEnabled} onChange={set('popupEnabled')} label={t('settings.updatePopupEnable')}
        description={t('settings.updatePopupEnableDesc')} />
    </SettingsGroup>
  )
}
