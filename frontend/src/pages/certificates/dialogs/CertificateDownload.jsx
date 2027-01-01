/** The export dialog of one certificate, with the rights this account has on it: a list row or one just issued. */
import { useTranslation } from 'react-i18next'
import { certificatesService } from '../../../services'
import { useNotification } from '../../../contexts'
import { usePermission } from '../../../hooks'
import { useCertificateProfiles } from '../../../hooks/useCodeSigning'
import { canExportPrivateKey } from '../../../lib/exportPermissions'
import { caIdOf } from '../../../lib/caScope'
import { downloadExport } from '../../../lib/exportDownload'
import { keyKept } from '../certificateSources'
import { ExportDialog } from './ExportDialog'

export function CertificateDownload({ certificate, cas = [], onClose }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { hasPermission, canOnCa, canWrite } = usePermission()
  const signing = useCertificateProfiles(certificate, hasPermission('read:code_signing'))
  const name = certificate.common_name || certificate.cn || certificate.subject || ''
  const onExport = async (format, options = {}) => {
    try {
      await downloadExport(certificatesService.export(certificate.id, format, options), { format, name: name || 'certificate' })
      showSuccess(t('messages.success.export.certificate'))
    } catch (err) {
      showError(err?.status ? err.message : t('messages.errors.exportFailed.certificate'))
    }
  }
  return (
    <ExportDialog open onClose={onClose} entityType="certificate" entityName={name} hasPrivateKey={!!certificate.has_private_key}
      keyAlgorithm={certificate.key_algorithm || certificate.key_type} relatedCertificateId={certificate.related_certificate_id ?? null}
      canExportKey={canExportPrivateKey('certificate', { hasPermission: (p) => (canOnCa ? canOnCa(p, caIdOf(certificate, cas)) : hasPermission(p)), canWrite })}
      keyKept={keyKept(certificate)} reservedTo={signing[0]?.name} onExport={onExport} chainVariantsFor={{ type: 'certificate', id: certificate.id }} />
  )
}
