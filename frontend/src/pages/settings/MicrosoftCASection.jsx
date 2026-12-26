import { useTranslation } from 'react-i18next'
import { Btn, EmptyBlock, HeadActions, Pill } from '../../components/atelier'
import ObjectList from '../../components/settings/ObjectList'
import { formatDate } from '../../lib/utils'

// A connection's authentication method in the words of its form
const AUTH_WORDS = { certificate: 'msca.authCertificate', kerberos: 'msca.authKerberos', basic: 'msca.authBasic' }

export default function MicrosoftCASection({ mscaConnections, mscaLoading, mscaTesting, handleMscaCreate, handleMscaEdit, handleMscaToggle, handleMscaTest, handleMscaSyncCrl, handleMscaPublishCrl, handleMscaInventorySync, handleMscaCaControl, setMscaConfirmDelete, hasPermission }) {
  const { t } = useTranslation()
  // Test, enable and edit write the connection (write:settings), deleting it is delete:settings
  const canWrite = hasPermission('write:settings')
  const admin = hasPermission('admin:system')
  const sep = t('work.sep')
  // The outcome of a test or a sync in words, not a check mark
  const outcome = (ok) => t(ok ? 'common.success' : 'common.failed')
  const auth = (row) => (AUTH_WORDS[row.auth_method] ? t(AUTH_WORDS[row.auth_method]) : row.auth_method)
  const lastTest = (row) => (row.last_test_at ? `${outcome(row.last_test_result === 'success')}, ${formatDate(row.last_test_at)}` : '—')
  // The syncs and the admin channel a connection runs, each on its line
  const runs = (row) => {
    const lines = [
      row.crl_sync_enabled && row.last_crl_sync_at
        && `${t('msca.lastCrlSync')}${sep}${outcome(row.last_crl_sync_result?.startsWith('success'))}, ${formatDate(row.last_crl_sync_at)}`,
      row.inventory_sync_enabled && row.last_inventory_sync_at
        && `${t('msca.lastInventorySync')}${sep}${outcome(row.last_inventory_sync_result?.startsWith('success'))}, ${formatDate(row.last_inventory_sync_at)}`,
      row.winrm_enabled && `${t('msca.adminChannel')}${sep}WinRM ${row.winrm_transport} · ${row.winrm_host || row.server}:${row.winrm_port}`,
    ].filter(Boolean)
    return lines.length ? lines.map((line) => <span key={line} className="rl-meta">{line}</span>) : '—'
  }
  const actions = (row) => {
    const testing = mscaTesting ? t('msca.testRunning') : undefined
    // What a disabled connection or a running test holds back says so
    const why = row.enabled ? testing : t('msca.enableFirst')
    return {
      main: canWrite && { id: 'test', icon: 'send', label: t('msca.testConnection'), disabled: mscaTesting, title: testing, onClick: () => handleMscaTest(row) },
      more: [
        canWrite && { id: 'edit', icon: 'edit', label: t('common.edit'), onClick: () => handleMscaEdit(row) },
        row.winrm_enabled && admin && { id: 'control', icon: 'activity', label: t('msca.caControl'), disabled: !row.enabled, title: row.enabled ? undefined : why, onClick: () => handleMscaCaControl(row) },
        row.crl_sync_enabled && hasPermission('write:certificates') && { id: 'sync-crl', icon: 'refresh', label: t('msca.syncCrlNow'), write: true, disabled: !!why, title: why, onClick: () => handleMscaSyncCrl(row) },
        row.winrm_enabled && admin && { id: 'publish-crl', icon: 'crl', label: t('msca.publishCrl'), write: true, disabled: !!why, title: why, onClick: () => handleMscaPublishCrl(row) },
        row.inventory_sync_enabled && admin && { id: 'inventory', icon: 'download', label: t('msca.inventorySyncNow'), write: true, disabled: !!why, title: why, onClick: () => handleMscaInventorySync(row) },
        canWrite && { id: 'toggle', icon: row.enabled ? 'pause' : 'play', label: t(row.enabled ? 'common.disable' : 'common.enable'), write: true, onClick: () => handleMscaToggle(row) },
        hasPermission('delete:settings') && { id: 'delete', icon: 'trash', label: t('common.delete'), write: true, danger: true, onClick: () => setMscaConfirmDelete(row) },
      ],
    }
  }
  return (
    <>
      {admin && mscaConnections.length > 0 && <HeadActions title={t('settings.tabs.microsoftCA')} actions={<Btn tone="primary" icon="plus" onClick={handleMscaCreate}>{t('msca.addConnection')}</Btn>} />}
      <ObjectList scope="msca" icon="plug" label={t('settings.tabs.microsoftCA')} rows={mscaConnections} loading={mscaLoading}
        words={(row) => [row.name, row.server, row.ca_name, row.default_template]} searchLabel={t('msca.searchPlaceholder')}
        columns={[
          { id: 'server', label: t('msca.serverColumn'), cell: (row) => <span className="mono">{row.server}{row.ca_name ? ` · ${row.ca_name}` : ''}</span>,
            title: (row) => row.server, kind: 'text', priority: 2, grow: true, sort: 'server', by: (row) => row.server },
          { id: 'template', label: t('msca.templateColumn'), cell: (row) => row.default_template || '—', kind: 'text', priority: 3, sort: 'template', by: (row) => row.default_template || null },
          { id: 'auth', label: t('msca.authColumn'), cell: (row) => <Pill icon="key" label={auth(row)} />, kind: 'fit', priority: 3, sort: 'auth', by: auth },
          { id: 'test', label: t('msca.lastTestColumn'), cell: lastTest, kind: 'fit', priority: 3, labelled: true, sort: 'test', by: (row) => (row.last_test_at ? Date.parse(row.last_test_at) : null) },
          { id: 'runs', label: t('msca.runsColumn'), cell: runs, kind: 'text', priority: 4 },
        ]}
        status={(row) => <Pill tone={row.enabled ? 'good' : 'muted'} label={t(row.enabled ? 'common.enabled' : 'common.disabled')} />} stateRank={(row) => (row.enabled ? 0 : 1)}
        actions={actions} onOpen={canWrite ? handleMscaEdit : undefined}
        empty={<EmptyBlock id="msca" icon="plug" title={t('msca.noConnections')} text={t('msca.noConnectionsDesc')}
          action={admin ? { label: t('msca.addConnection'), icon: 'plus', onClick: handleMscaCreate, primary: true } : undefined} />} />
    </>
  )
}
