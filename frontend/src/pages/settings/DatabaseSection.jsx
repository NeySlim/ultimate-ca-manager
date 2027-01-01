import { useTranslation } from 'react-i18next'
import { Btn, RecordList, RecordRow } from '../../components/atelier'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { formatDate } from '../../lib/utils'
import DatabaseBackendSection from './DatabaseBackendSection'
import { fact } from '../../components/atelier/facts'

export default function DatabaseSection({ dbStats, handleOptimizeDb, handleIntegrityCheck, handleExportDb, handleResetDb }) {
  const { t } = useTranslation()
  return (
    <>
      <DatabaseBackendSection more={[
        fact(t('settings.totalCertificates'), dbStats?.certificates),
        fact(t('common.cas'), dbStats?.cas),
        fact(t('settings.lastOptimized'), dbStats?.last_optimized && dbStats.last_optimized !== 'Never' ? formatDate(dbStats.last_optimized) : null),
      ]} />
      <SettingsGroup legend={t('settings.maintenance')} grid={false}>
        <div className="settings-actions">
          <Btn icon="server" onClick={handleOptimizeDb}>{t('settings.optimizeDatabase')}</Btn>
          <Btn icon="shield" onClick={handleIntegrityCheck}>{t('settings.integrityCheck')}</Btn>
          <Btn icon="download" onClick={handleExportDb}>{t('settings.exportDatabase')}</Btn>
        </div>
        <p className="small muted">{t('settings.exportDatabaseHint')}</p>
      </SettingsGroup>

      {/* The reset as a record of the mockup's list: what it does, its danger button on the right */}
      <SettingsGroup legend={t('settings.dangerZone')} grid={false}>
        <RecordList>
          <RecordRow title={t('settings.databaseReset')} meta={t('settings.databaseResetDesc')}
            action={<Btn tone="danger" icon="trash" onClick={handleResetDb}>{t('settings.resetDatabase')}</Btn>} />
        </RecordList>
      </SettingsGroup>
    </>
  )
}
