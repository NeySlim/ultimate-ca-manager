import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { systemService } from '../../../services'
import { useNotification } from '../../../contexts'
import { downloadBlob } from '../../../lib/utils'
import { reportSilentFailure } from '../../../lib/silentFailure'
import { afterDatabaseReset } from '../databaseReset'
import DatabaseSection from '../DatabaseSection'

export default function DatabasePanel() {
  const { t } = useTranslation()
  const { showSuccess, showError, showConfirm, showPrompt } = useNotification()
  const [stats, setStats] = useState(null)
  const load = useCallback(async () => {
    try {
      const read = (await systemService.getDatabaseStats()).data || {}
      setStats({ certificates: read.counts?.certificates || 0, cas: read.counts?.cas || 0, size_mb: read.size_mb || null, last_optimized: read.last_vacuum || null })
    } catch (error) { reportSilentFailure('loadDbStats', error) }
  }, [])
  useEffect(() => { load() }, [load])

  const optimize = async () => {
    try {
      await systemService.optimizeDatabase()
      showSuccess(t('messages.success.database.optimized'))
      await load()
    } catch (error) { showError(error.message || t('messages.errors.database.optimizeFailed')) }
  }
  const check = async () => {
    try {
      const result = (await systemService.integrityCheck())?.data || {}
      if (result.passed) showSuccess(t('messages.success.database.integrityPassed'))
      else showError(t('settings.integrityErrors', { count: result.errors }))
      await load()
    } catch (error) { showError(error.message || t('messages.errors.database.integrityFailed')) }
  }
  const exportAll = async () => {
    try {
      downloadBlob(await systemService.exportDatabase(), `ucm-database-${new Date().toISOString().split('T')[0]}.sql`)
      showSuccess(t('messages.success.export.database'))
    } catch (error) { showError(error.message || t('messages.errors.database.exportFailed')) }
  }
  const resetAll = async () => {
    const confirmed = await showConfirm(t('settings.resetDbWarning'), { title: t('settings.resetDatabase'), confirmText: t('common.next'), variant: 'danger' })
    if (!confirmed) return
    const typed = await showPrompt(t('settings.typeYesToConfirm'), { title: t('settings.finalConfirmation'), placeholder: 'YES' })
    if (typed !== 'YES') { showError(t('settings.resetDbCancelled')); return }
    try {
      const response = await systemService.resetDatabase()
      await afterDatabaseReset(response, { t, showConfirm, showSuccess, reload: () => window.location.reload() })
    } catch (error) { showError(error.message || t('messages.errors.database.resetFailed')) }
  }

  return <DatabaseSection dbStats={stats} handleOptimizeDb={optimize} handleIntegrityCheck={check} handleExportDb={exportAll} handleResetDb={resetAll} />
}
