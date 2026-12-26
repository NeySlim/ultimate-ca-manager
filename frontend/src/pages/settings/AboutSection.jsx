import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, RecordList, RecordRow } from '../../components/atelier'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { systemService } from '../../services'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { downloadBlob } from '../../lib/utils'
import SettingsFold from '../../components/settings/SettingsFold'
import FipsPreflightPanel from './FipsPreflightPanel'
import CompliancePreflightPanel from './CompliancePreflightPanel'
import { KOFI_URL } from '../../lib/support'

const REPO = 'https://github.com/NeySlim/ultimate-ca-manager'

export default function AboutSection() {
  const { t } = useTranslation()
  const { showError, showSuccess } = useNotification()
  const { isAdmin, hasPermission } = usePermission()
  const maySystem = hasPermission('admin:system')
  const mayProfile = hasPermission('admin:settings')
  const [bundleLoading, setBundleLoading] = useState(false)

  const handleDownloadBundle = async () => {
    setBundleLoading(true)
    try {
      const blob = await systemService.downloadLogBundle()
      // Filename from Content-Disposition if present, else fallback.
      downloadBlob(blob, `ucm-logs-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '')}.zip`)
      showSuccess(t('settings.about.logBundleSuccess'))
    } catch (error) {
      showError(error.message || t('settings.about.logBundleFailed'))
    } finally {
      setBundleLoading(false)
    }
  }

  const links = [
    { href: REPO, title: 'GitHub', meta: t('settings.about.sourceCode') },
    { href: `${REPO}/issues`, title: t('settings.about.issues'), meta: t('settings.about.reportBugs') },
    { href: `${REPO}/wiki`, title: t('settings.about.documentation'), meta: t('settings.about.wikiGuides') },
    { href: KOFI_URL, title: t('settings.about.support'), meta: t('settings.about.supportDesc') },
  ]

  return (
    <>
      {(isAdmin() || maySystem || mayProfile) && <SettingsFold title={t('settings.about.diagnostic')} grid={false} lazy>
        <div className="settings-stack">
          {isAdmin() && (
            <RecordList>
              <RecordRow title={t('settings.about.logBundle')} meta={t('settings.about.logBundleHint')}
                action={(
                  <Btn icon="archive" onClick={handleDownloadBundle} disabled={bundleLoading}>
                    {bundleLoading ? t('common.preparing') : t('common.download')}
                  </Btn>
                )} />
            </RecordList>
          )}
          {maySystem && <FipsPreflightPanel />}
          {(maySystem || mayProfile) && <CompliancePreflightPanel />}
        </div>
      </SettingsFold>}
      <SettingsGroup legend={t('settings.about.title')} grid={false}>
        <RecordList>
          <RecordRow title="GNU AGPL v3.0 only" meta={`© 2025-2026 Lionel Alarcon: ${t('settings.about.licenseDesc')}`} />
          {links.map((link) => (
            <RecordRow key={link.href} meta={link.meta}
              title={<a className="text-link" href={link.href} target="_blank" rel="noopener noreferrer">{link.title}</a>} />
          ))}
        </RecordList>
      </SettingsGroup>
    </>
  )
}
