/** One service of the server (EST, TSA): its configuration and figures read at the opening, its lists with the settings. */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../../contexts'

/**
 * @param {() => Promise<object>} read  the configuration and the figures: { config, stats }
 * @param {boolean} settings  whether the settings are shown, which need `lists`
 * @param {() => Promise<object>} lists  what only the settings need, read once; `listsError`: why they were not, `reloadLists` again
 */
export function useService({ read, lists, settings, failure }) {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const [data, setData] = useState({ loading: true, error: null, config: {}, stats: {} })
  const [listed, setListed] = useState({})
  const load = useCallback(async () => {
    try {
      const held = await read()
      setData({ loading: false, error: null, held: true, ...held })
      return true
    } catch (error) {
      // A later read that fails keeps what is shown, and what is being edited
      setData((d) => ({ ...d, loading: false, error: d.held ? null : error }))
      showError(error.message || t(failure))
      return false
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const loadLists = useCallback(() => lists().then(setListed).catch((error) => {
    setListed((l) => ({ ...l, listsError: error }))
    showError(error.message || t(failure))
  }), []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [load])
  useEffect(() => { if (settings) loadLists() }, [settings, loadLists])
  return { ...data, ...listed, reloadLists: loadLists, reload: async () => (await Promise.all([load(), settings && loadLists()]))[0] }
}
