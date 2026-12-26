/** The external account binding of the server: whether it is required, and its credentials. */
import { useEffect, useState } from 'react'
import { usePermission } from '../../../hooks'
import { acmeService } from '../../../services'
import SectionWait from '../../settings/SectionWait'
import EabTab from '../EabTab'
import { useServiceActions } from '../../protocols/useServiceActions'

export default function EabView(props) {
  const { canWrite, canDelete } = usePermission()
  const { run } = useServiceActions()
  // null until read: a rule not read is neither off nor editable
  const [required, setRequired] = useState(null)
  const [error, setError] = useState(null)
  const read = () => {
    setError(null)
    acmeService.getEabRequired().then((res) => setRequired(!!res.data?.eab_required)).catch(setError)
  }
  useEffect(read, [])
  const toggle = async (value) => {
    if (await run(() => acmeService.setEabRequired(value), 'acme.eab.requiredUpdated', 'acme.eab.requiredUpdateFailed')) setRequired(value)
  }
  return <EabTab {...props} eabRequired={required} eabRequiredUnread={error && <SectionWait id="eab-required" error={error} onRetry={read} />}
    onToggleEabRequired={toggle} canWrite={canWrite('acme')} canDelete={canDelete('acme')} />
}
