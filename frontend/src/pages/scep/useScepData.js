/** What the SCEP page reads at its opening, and the lists read when a view or a form first needs them. */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../../contexts'
import { casService, scepService, templatesService } from '../../services'

const NONE = []
const START = { config: {}, stats: {}, profiles: NONE, loading: true, error: null }

export function useScepData() {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const [data, setData] = useState(START)
  const reload = useCallback(async () => {
    try {
      const [config, stats, profiles] = await Promise.all([scepService.getConfig(), scepService.getStats(), scepService.getProfiles()])
      setData({ config: config.data || {}, stats: stats.data || {}, profiles: profiles.data || NONE, loading: false, error: null })
    } catch (error) {
      setData((d) => ({ ...d, loading: false, error }))
      showError(error.message || t('messages.errors.loadFailed.scep'))
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { reload() }, [reload])
  const setProfile = (id, patch) => setData((d) => ({ ...d, profiles: d.profiles.map((p) => (p.id === id ? { ...p, ...patch } : p)) }))
  return { ...data, reload, setProfile }
}

/** A list read once `wanted`, then kept; null until it is there. A refusal gives an empty list and `onError`. */
function useOnDemand(read, wanted, onError) {
  const [list, setList] = useState(null)
  const asked = useRef(false)
  useEffect(() => {
    if (!wanted || asked.current) return
    asked.current = true
    read().then((res) => setList(res.data || NONE)).catch((error) => { asked.current = false; setList(NONE); onError?.(error) })
  }, [wanted]) // eslint-disable-line react-hooks/exhaustive-deps
  return list
}

const enrolling = async () => ({ data: ((await templatesService.getAll()).data || NONE).filter((tpl) => tpl.template_type !== 'ca') })

/** The authorities, and the templates a profile may be bound to. */
export function useScepLists({ cas, templates }) {
  const { t } = useTranslation()
  const { showError } = useNotification()
  return {
    cas: useOnDemand(casService.getAll, cas, (error) => showError(error.message || t('messages.errors.loadFailed.scep'))),
    templates: useOnDemand(enrolling, templates),
  }
}
