/** Last saves of the settings, as the audit log records them (who, when, what). */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { auditService } from '../../services'
import { formatDate } from '../../lib/utils'
import { reportSilentFailure } from '../../lib/silentFailure'
import { RecordList, RecordRow, SkeletonPanel } from '../../components/atelier'

// Only what a save writes: a manual renewal run or an OAuth consent is no save
const SAVES = ['settings_update', 'syslog_config_updated', 'mtls_settings_update', 'ct_settings_updated']
const SHOWN = 5

// The audit log names a save in English: the known names and fixed details in the reader's
// language, as the mockup writes them (« SMTP modifié »); any other text is shown as recorded
const TITLES = {
  'General Settings': 'settings.history.general',
  'Email/SMTP Settings': 'settings.history.smtp',
  'Email Template': 'settings.history.template',
  'Notification Settings': 'settings.history.notifications',
  'Auto-Renewal Settings': 'settings.history.autoRenewal',
  'UCM Update Settings': 'settings.history.autoUpdate',
  'UCM Update': 'settings.history.update',
  syslog: 'settings.history.syslog',
  mTLS: 'settings.history.mtls',
}
const ACTIONS = { ct_settings_updated: 'settings.history.ct' }
const DETAILS = {
  'Updated general settings': 'settings.history.generalDetail',
  'Updated email/SMTP settings': 'settings.history.smtpDetail',
  'Updated email template': 'settings.history.templateDetail',
  'Reset email template to default': 'settings.history.templateResetDetail',
  'Updated notification settings': 'settings.history.notificationsDetail',
  'Updated certificate auto-renewal configuration': 'settings.history.autoRenewalDetail',
  'Certificate Transparency settings updated': 'settings.history.ctDetail',
}

export default function SettingsHistory() {
  const { t } = useTranslation()
  const [entries, setEntries] = useState(null)
  useEffect(() => {
    let live = true
    auditService.getLogs({ resource_type: 'settings', success: true, per_page: 25 })
      .then((res) => { if (live) setEntries((Array.isArray(res?.data) ? res.data : []).filter((e) => SAVES.includes(e.action)).slice(0, SHOWN)) })
      .catch((error) => { reportSilentFailure('loadSettingsLog', error); if (live) setEntries([]) })
    return () => { live = false }
  }, [])
  const title = (entry) => {
    const key = TITLES[entry.resource_name] || ACTIONS[entry.action]
    return key ? t(key) : (entry.resource_name || entry.action)
  }
  const detail = (text) => (DETAILS[text] ? t(DETAILS[text]) : text)
  if (!entries) return <SkeletonPanel label={t('common.loading')} />
  return (
    <RecordList empty={t('settings.historyEmpty')}>
      {entries.map((entry) => (
        <RecordRow key={entry.id} title={title(entry)} meta={entry.details && detail(entry.details)}
          badge={<span className="rl-meta">{entry.username} · {formatDate(entry.timestamp, { time: true })}</span>} />
      ))}
    </RecordList>
  )
}
