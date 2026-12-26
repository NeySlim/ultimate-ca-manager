/** Windows: automatic enrollment, the Active Directory connectors and the Microsoft CAs, in tabs. */
import { useTranslation } from 'react-i18next'
import { lazyWithRetry } from '../navigation/pages'
import TabbedSettings from './settings/TabbedSettings'
import { titleKey } from '../navigation/registry'

const TABS = [
  { id: 'autoenrollment', labelKey: 'windows.autoenrollment', card: true, Panel: lazyWithRetry(() => import('./settings/XcepWstepSection')) },
  { id: 'adConnector', labelKey: 'settings.tabs.adConnector', Panel: lazyWithRetry(() => import('./settings/AdConnectorSection')) },
  { id: 'microsoftCA', labelKey: 'settings.tabs.microsoftCA', Panel: lazyWithRetry(() => import('./settings/panels/MicrosoftCAPanel')) },
]

export default function WindowsPage() {
  const { t } = useTranslation()
  return <TabbedSettings id="windows" title={t(titleKey('windows'))} tabs={TABS} />
}
