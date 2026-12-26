/** The orders of the ACME server, the one a link names (?order=N) opened in the dock. */
import { useState } from 'react'
import { acmeService } from '../../../services'
import LocalOrdersTab from '../LocalOrdersTab'
import { useLinkedOrder } from '../useLinkedOrder'

export default function LocalOrdersView({ onTotal }) {
  const [linked, setLinked] = useState(null)
  useLinkedOrder({
    read: acmeService.getLocalOrder, onOrder: setLinked,
    failing: (order) => String(order.status).toLowerCase() === 'invalid',
  })
  return <LocalOrdersTab linkedOrder={linked} onCloseLinked={() => setLinked(null)} onTotal={onTotal} />
}
