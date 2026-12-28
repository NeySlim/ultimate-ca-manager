import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../contexts'
import { reportCaRevocation } from '../lib/caRevocation'
import { reportFailure } from '../lib/cabfReport'

/** submit(call, done): runs a revocation and tells its outcome; onDone once something changed. */
export function useCaRevocation(onDone) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning, showConfirm } = useNotification()
  const [busy, setBusy] = useState(false)
  const submit = useCallback(async (call, done) => {
    setBusy(true)
    try {
      const applied = reportCaRevocation(await call(), done, { t, showSuccess, showWarning })
      if (applied) onDone?.()
    } catch (err) {
      reportFailure(err, t('cas.keyCerts.revokeFailed'), { showError, showConfirm }, t)
    } finally {
      setBusy(false)
    }
  }, [onDone, showSuccess, showError, showWarning, showConfirm, t])
  return { busy, submit }
}
