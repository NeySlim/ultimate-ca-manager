/**
 * The general settings of one section: read when it opens, edited as a draft, then only the changed keys
 * are sent. `settings` stays null until the first read answers; `error` says it did not.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { settingsService } from '../../services'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { useTheme } from '../../contexts/ThemeContext'
import { changedKeys, useFieldErrors, useSavePart } from '../../hooks/useSaveParts'
import { setAppTimezone } from '../../stores/timezoneStore'
import { setDateFormat, setShowTime } from '../../stores/dateFormatStore'
import { fieldMessages, refusalMessage } from './fieldChecks'
import { withoutAdminOnly } from './adminOnlySettings'

const pick = (obj, keys) => Object.fromEntries(keys.filter((k) => k in (obj || {})).map((k) => [k, obj[k]]))
const pendingOf = (draft, saved) => changedKeys(draft, saved, [...new Set([...Object.keys(saved || {}), ...Object.keys(draft || {})])])

export function useSettingsDraft({ onSaved } = {}) {
  const { t } = useTranslation()
  const { showWarning } = useNotification()
  const { hasPermission } = usePermission()
  const { setInstanceTheme } = useTheme()
  const { errors, clearError } = useFieldErrors()
  const [state, setState] = useState({ draft: null, saved: null, error: null })
  const latest = useRef(state)
  latest.current = state

  // `sent`: what a save has just stored; any other change, or a newer one, survives the read
  const load = useCallback(async (sent = {}) => {
    try {
      const res = await settingsService.getAll()
      const saved = res?.data || res || {}
      setState((s) => {
        const changed = s.draft ? pendingOf(s.draft, s.saved).filter((k) => !(k in sent)) : []
        const pending = [...changed, ...Object.keys(sent).filter((k) => s.draft[k] !== sent[k])]
        return { saved, draft: { ...saved, ...pick(s.draft, pending) }, error: null }
      })
    } catch (error) {
      // A read again that fails keeps what is shown, what was just stored included
      setState((s) => (s.draft ? { ...s, saved: { ...s.saved, ...sent } } : { ...s, error }))
    }
  }, [])
  useEffect(() => { load() }, [load])

  const update = (key, value) => {
    clearError(key)
    // The password check depends on the schedule switch: changing it settles the mark too
    if (key === 'auto_backup_enabled') clearError('backup_password')
    setState((s) => ({ ...s, draft: { ...s.draft, [key]: value } }))
  }
  // A value a route of its own has just stored: no change left to save
  const store = (patch) => setState((s) => ({ ...s, draft: { ...s.draft, ...patch }, saved: { ...s.saved, ...patch } }))

  const changed = state.draft ? pendingOf(state.draft, state.saved) : []

  const save = async () => {
    const sent = pick(latest.current.draft, changed)
    try {
      const response = await settingsService.updateBulk(withoutAdminOnly(sent, hasPermission('admin:settings')))
      const { restart_message: restart, ignored_keys: ignored = [] } = response?.data || {}
      if (ignored.length) showWarning(t('settings.adminKeysIgnored', { keys: ignored.join(', ') }))
      if (restart) showWarning(restart)
      if (sent.timezone) setAppTimezone(sent.timezone)
      if (sent.date_format) setDateFormat(sent.date_format)
      if (sent.show_time !== undefined) setShowTime(sent.show_time !== 'false' && sent.show_time !== false)
      // The stored default applies to this page at once, never a draft before its save
      const { instance_theme_family: family, instance_theme_mode: mode } = latest.current.draft
      if (('instance_theme_family' in sent || 'instance_theme_mode' in sent) && family && !ignored.includes('instance_theme_family')) {
        setInstanceTheme?.({ family, mode })
      }
      await load(sent)
      await onSaved?.(Object.keys(sent))
      return { ok: true }
    } catch (error) {
      return { ok: false, message: refusalMessage(error, t, t('messages.errors.updateFailed.settings')) }
    }
  }
  const reset = () => setState((s) => ({ ...s, draft: s.saved }))
  useSavePart('settings', { changed, check: () => fieldMessages({ settings: state.draft }, changed, t), save, reset })

  return { settings: state.draft, saved: state.saved, error: state.error, load, update, store, fieldErrors: errors }
}
