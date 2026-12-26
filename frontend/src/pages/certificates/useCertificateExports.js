/**
 * What the certificates list exports: one row, the ticked ones or every result of the query, as PEM
 * by the server or as CSV and JSON from the rows read.
 */
import { useTranslation } from 'react-i18next'
import { certificatesService } from '../../services'
import { useNotification } from '../../contexts'
import { extractCN, certificateNames, downloadBlob, warnSkippedExport, exportToCSV, exportToJSON } from '../../lib/utils'
import { fetchPages } from '../../lib/fetchAllPages'
import { downloadExport } from '../../lib/exportDownload'
import { certificateKeyLabel } from '../../lib/certificateDetail'
import { issuerOf } from './certificateRows'
import { sourceLabel, sourceOf } from './certificateSources'

const EXPORT_MAX = 10000

// The row as the table shows it; the exports use the same one
export function normalizeCertificate(cert) {
  const { name, subtitle } = certificateNames(cert)
  return {
    ...cert,
    status: cert.revoked ? 'revoked' : cert.status,
    cn: name || extractCN(cert.subject) || (cert.san_dns ? JSON.parse(cert.san_dns)[0] : null) || 'Certificate',
    subtitle,
  }
}

/** listParams: a ref to the query as last sent; total: the results it counts. */
export function useCertificateExports({ listParams, total }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning } = useNotification()
  const readPage = async (paging) => {
    const res = await certificatesService.getAll({ ...listParams.current, ...paging })
    return { ...res, data: (res.data || []).map(normalizeCertificate) }
  }
  const allRows = async () => {
    const { rows: list, complete } = await fetchPages(readPage, { perPage: 100, max: EXPORT_MAX })
    if (!complete) throw new Error(t('table.exportFailed'))
    return list
  }
  const metadata = (r) => ({
    id: r.id, common_name: r.cn, description: r.subtitle || '', issuer: issuerOf(r), source: sourceLabel(sourceOf(r), t),
    status: r.status, expires: r.valid_to, algorithm: certificateKeyLabel(r, t) || '', serial: r.serial_number || '', template: r.template_name || '',
    comment: r.comment || '',
  })
  const csvColumns = [
    ['id', 'ID'], ['common_name', t('common.commonName')], ['description', t('common.description')], ['issuer', t('common.issuer')],
    ['source', t('certificates.source')], ['status', t('certificates.state')], ['expires', t('certificates.expiry')],
    ['algorithm', t('common.keyAlgorithm')], ['serial', t('inspector.cert.serial')], ['template', t('certificates.template')],
    ['comment', t('certificates.comment')],
  ].map(([key, header]) => ({ key, header }))
  /** Exports `picked`, or every result without it; true once done. */
  const exportList = async (format, picked) => {
    try {
      const every = !picked
      const list = picked || await allRows()
      if (format === 'pem') {
        const blob = await certificatesService.bulkExport(list.map((c) => c.id), 'pem')
        if (blob) downloadBlob(blob, 'certificates_export.pem')
        showSuccess(t('certificates.bulkExported', { count: blob?.exportedCount ?? list.length }))
        // A cut export with unreadable certificates is one warning, the cap first
        const skipped = blob?.skippedCount || 0
        if (every && total > EXPORT_MAX && skipped) {
          showWarning(t('table.exportTruncatedSkipped', { count: blob?.exportedCount ?? EXPORT_MAX - skipped, total, skipped }))
        } else if (every && total > EXPORT_MAX) showWarning(t('table.exportTruncated', { count: EXPORT_MAX, total }))
        else warnSkippedExport(blob, t, showWarning)
      } else {
        const data = list.map(metadata)
        if (format === 'csv') exportToCSV(data, csvColumns, 'certificates')
        else exportToJSON(data, 'certificates')
      }
      // Every result is read up to EXPORT_MAX, whatever the format: say what was left out
      if (format !== 'pem' && every && total > EXPORT_MAX) showWarning(t('table.exportTruncated', { count: EXPORT_MAX, total }))
      return true
    } catch (err) {
      showError(err?.status ? err.message : t('messages.errors.exportFailed.certificate'))
      return false
    }
  }

  const exportOne = async (cert, format, options = {}) => {
    try {
      await downloadExport(certificatesService.export(cert.id, format, options), { format, name: cert.common_name || cert.cn || 'certificate' })
      showSuccess(t('messages.success.export.certificate'))
    } catch (err) {
      showError(err?.status ? err.message : t('messages.errors.exportFailed.certificate'))
    }
  }
  return { exportList, exportOne }
}
