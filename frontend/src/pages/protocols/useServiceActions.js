import { useTranslation } from 'react-i18next'
import { useNotification } from '../../contexts'
import { failureText } from '../../services/connectionTest'

/** The writes of the protocol pages: each says its outcome and has the view read again (`reload`). */
export function useServiceActions(reload) {
  const { t } = useTranslation()
  const { showSuccess, showError, showConfirm } = useNotification()

  /** Runs `call`; its answer, or null once its refusal was said. `done`: a key, or [key, values]. `anyway` reads again after a refusal too. */
  const run = async (call, done, failed, { anyway = false } = {}) => {
    try {
      const answer = (await call()) ?? {}
      if (done) showSuccess(t(...[].concat(done)))
      reload?.()
      return answer
    } catch (error) {
      showError(failureText(t, error) || t(failed))
      if (anyway) reload?.()
      return null
    }
  }
  /** Asks before a removal or a deactivation. */
  const confirmed = (text, title, confirmText = t('common.delete')) => showConfirm(text, { title, confirmText, variant: 'danger' })
  return { run, confirmed }
}
