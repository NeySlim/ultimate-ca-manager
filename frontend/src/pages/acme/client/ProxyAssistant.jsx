/** The assistant of the ACME proxy with what it alone reads: the provider types and whether UCM requires an EAB. */
import { useEffect, useState } from 'react'
import { usePermission } from '../../../hooks'
import { acmeService } from '../../../services'
import ProxySetupWizard from '../ProxySetupWizard'

export default function ProxyAssistant({ data, ...rest }) {
  const { canDelete } = usePermission()
  const [types, setTypes] = useState([])
  const [eabRequired, setEabRequired] = useState(false)
  useEffect(() => {
    acmeService.getDnsProviderTypes().then((res) => setTypes(res.data || [])).catch(() => {})
    acmeService.getEabRequired().then((res) => setEabRequired(!!res.data?.eab_required)).catch(() => {})
  }, [])
  return (
    <ProxySetupWizard dnsProviders={data.providers} dnsProviderTypes={types} acmeDomains={data.domains} caAccounts={data.accounts}
      clientSettings={data.settings} eabRequired={eabRequired} canDelete={canDelete('acme')} {...rest} />
  )
}
