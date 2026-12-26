import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../../contexts'
import { useLinkedId } from '../../hooks/useLinkedId'
import { stateLabel } from '../../lib/stateLabel'

/**
 * The order a link names (?order=N, from the work queue or a notification): read by its id, given to `onOrder`,
 * and said handled or gone when nothing is left to do. `read` null: another view is shown.
 */
export function useLinkedOrder({ read, failing, onOrder }) {
  const { t } = useTranslation()
  const { showInfo, showError } = useNotification()
  const linked = useLinkedId('order')
  const on = Boolean(read)
  const latest = useRef(null)
  latest.current = { read, failing, onOrder }
  useEffect(() => {
    if (!linked || !on) return undefined
    let live = true
    latest.current.read(linked).then((res) => {
      const order = res?.data
      if (!live || !order) return
      const handled = !latest.current.failing(order)
      latest.current.onOrder(order)
      if (handled) showInfo(t('overview.link.handled', { id: order.id, status: stateLabel(t, order.status) }))
    }).catch((error) => {
      if (!live) return
      if (error?.status === 404) showInfo(t('overview.link.gone', { id: linked }))
      else showError(error.message || t('messages.errors.loadFailed.acme'))
    })
    return () => { live = false }
  }, [linked, on]) // eslint-disable-line react-hooks/exhaustive-deps
}
