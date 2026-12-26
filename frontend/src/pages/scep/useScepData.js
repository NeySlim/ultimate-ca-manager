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
      setData({ config: config.data || {}, stats: stats.data || {}, profiles: profiles.data || NONE, loading: false, error: null, held: true })
      return true
    } catch (error) {
      // A later read that fails keeps what is shown, and what is being edited
      setData((d) => ({ ...d, loading: false, error: d.held ? null : error }))
      showError(error.message || t('messages.errors.loadFailed.scep'))
      return false
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { reload() }, [reload])
  const setProfile = (id, patch) => setData((d) => ({ ...d, profiles: d.profiles.map((p) => (p.id === id ? { ...p, ...patch } : p)) }))
  return { ...data, reload, setProfile }
}

/** A list read once `wanted`, then kept; null until it is there. A refusal gives an empty list, `error` and `onError`. */
function useOnDemand(read, wanted, onError) {
  const [{ list, error }, setState] = useState({ list: null, error: null })
  const asked = useRef(false)
  const load = () => {
    asked.current = true
    return read().then((res) => setState({ list: res.data || NONE, error: null }))
      .catch((e) => { asked.current = false; setState({ list: NONE, error: e }); onError?.(e) })
  }
  useEffect(() => { if (wanted && !asked.current) load() }, [wanted]) // eslint-disable-line react-hooks/exhaustive-deps
  return { list, error, load }
}

const enrolling = async () => ({ data: ((await templatesService.getAll()).data || NONE).filter((tpl) => tpl.template_type !== 'ca') })

/** The authorities, and the templates a profile may be bound to. */
export function useScepLists({ cas, templates }) {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const authorities = useOnDemand(() => casService.getAll(), cas, (error) => showError(error.message || t('messages.errors.loadFailed.scep')))
  return { cas: authorities.list, casError: authorities.error, readCas: authorities.load, templates: useOnDemand(enrolling, templates).list }
}
