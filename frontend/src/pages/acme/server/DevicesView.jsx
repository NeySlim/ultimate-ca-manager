/** The devices enrolled by attestation, with the authorities their settings choose from. */
import { useEffect, useState } from 'react'
import { usePermission } from '../../../hooks'
import { casService } from '../../../services'
import DevicesTab from '../DevicesTab'

export default function DevicesView(props) {
  const { canWrite, canDelete } = usePermission()
  const [cas, setCas] = useState([])
  useEffect(() => { casService.getAll().then((res) => setCas(res.data || [])).catch(() => {}) }, [])
  return <DevicesTab {...props} cas={cas} canWrite={canWrite('acme')} canDelete={canDelete('acme')} />
}
