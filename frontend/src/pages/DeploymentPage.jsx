/** Deployment: the targets certificates are pushed to, what was sent, and the automatic renewal that feeds them. */
import { useTranslation } from 'react-i18next'
import { lazyWithRetry } from '../navigation/pages'
import TabbedSettings from './settings/TabbedSettings'
import { titleKey } from '../navigation/registry'

const TABS = [
  { id: 'targets', labelKey: 'deploy.tabTargets', Panel: lazyWithRetry(() => import('./settings/DeploySection')) },
  { id: 'history', labelKey: 'deploy.history.title', Panel: lazyWithRetry(() => import('./settings/DeployHistory')) },
  { id: 'renewal', labelKey: 'settings.autoRenewal', card: true, Panel: lazyWithRetry(() => import('./settings/panels/AutoRenewalPanel')) },
]

export default function DeploymentPage() {
  const { t } = useTranslation()
  return <TabbedSettings id="deployment" title={t(titleKey('deployment'))} tabs={TABS} />
}
