/** The external account binding of the server: whether it is required, and its credentials. */
import { useEffect, useState } from 'react'
import { usePermission } from '../../../hooks'
import { acmeService } from '../../../services'
import EabTab from '../EabTab'
import { useServiceActions } from '../../protocols/useServiceActions'

export default function EabView(props) {
  const { canWrite, canDelete } = usePermission()
  const { run } = useServiceActions()
  const [required, setRequired] = useState(false)
  useEffect(() => { acmeService.getEabRequired().then((res) => setRequired(!!res.data?.eab_required)).catch(() => {}) }, [])
  const toggle = async (value) => {
    if (await run(() => acmeService.setEabRequired(value), 'acme.eab.requiredUpdated', 'acme.eab.requiredUpdateFailed')) setRequired(value)
  }
  return <EabTab {...props} eabRequired={required} onToggleEabRequired={toggle} canWrite={canWrite('acme')} canDelete={canDelete('acme')} />
}
