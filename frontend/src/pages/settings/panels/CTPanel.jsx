import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { settingsService } from '../../../services'
import { changedKeys, useSavePart } from '../../../hooks/useSaveParts'
import { addCtLogUrl, removeCtLogUrl } from '../ctLogUrls'
import CTSection from '../CTSection'
import SectionWait from '../SectionWait'

export default function CTPanel() {
  const { t } = useTranslation()
  const [draft, setDraft] = useState(null)
  const [saved, setSaved] = useState(null)
  const [error, setError] = useState(null)
  const [url, setUrl] = useState('')
  const load = useCallback(async () => {
    setError(null)
    try {
      const read = (await settingsService.getCTSettings()).data || { enabled: false, auto_submit: false, log_urls: [] }
      setSaved(read)
      setDraft(read)
    } catch (e) { setError(e) }
  }, [])
  useEffect(() => { load() }, [load])

  useSavePart('ct', {
    changed: draft ? changedKeys(draft, saved, Object.keys({ ...saved, ...draft })).map((k) => `ct.${k}`) : [],
    save: async () => {
      try {
        await settingsService.updateCTSettings(draft)
        setSaved(draft)
        return { ok: true }
      } catch (e) { return { ok: false, message: e.message || t('settings.ctSettingsFailed') } }
    },
    reset: () => setDraft(saved),
  })
  if (!draft) return <SectionWait error={error} onRetry={load} />
  const add = () => {
    if (!url.trim()) return
    setDraft((d) => ({ ...d, log_urls: addCtLogUrl(d.log_urls, url.trim()) }))
    setUrl('')
  }
  return (
    <CTSection ctSettings={draft} setCtSettings={setDraft} ctNewLogUrl={url} setCtNewLogUrl={setUrl} handleCtAddLogUrl={add}
      handleCtRemoveLogUrl={(i) => setDraft((d) => ({ ...d, log_urls: removeCtLogUrl(d.log_urls, i) }))} />
  )
}
