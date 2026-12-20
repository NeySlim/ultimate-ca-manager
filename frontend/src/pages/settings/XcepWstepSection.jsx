import { useState, useEffect, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { Modal } from '../../components/atelier/Form'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { casService } from '../../services'
import WindowsSettingsPanel from './WindowsSettingsPanel'
import WindowsProfileList from './WindowsProfileList'
import WindowsProfileEditor from './WindowsProfileEditor'
import WindowsForestWizard from './WindowsForestWizard'
import { useSectionLoad } from '../../hooks/useSectionLoad'

/** Windows autoenrollment: the shared switches, then the enrollment profiles, one per realm. */
export default function XcepWstepSection({ hasPermission }) {
  const { t } = useTranslation()
  const [cas, setCas] = useState([])
  const [editing, setEditing] = useState(null) // a profile row, or {} for a new one
  const [reloadKey, setReloadKey] = useState(0)
  // The forest wizard waits for the shared settings' first answer and for no draft of them in the save bar
  const [settingsLoaded, setSettingsLoaded] = useState(false)
  const [pending, setPending] = useState(0)
  const [forestOpen, setForestOpen] = useState(false)
  // Where the wizard stopped, kept across its closes (not across a page reload)
  const [forestResume, setForestResume] = useState({})
  // Only the wizard's close reads the shared settings again: a profile saved must not drop their draft
  const [settingsKey, setSettingsKey] = useState(0)
  const markLoaded = useCallback(() => setSettingsLoaded(true), [])

  const track = useSectionLoad()
  useEffect(() => {
    let cancelled = false
    track(casService.getAll({ reuse: true })
      .then(response => { if (!cancelled) setCas(response.data || []) })
      .catch(() => {}))
    return () => { cancelled = true }
  }, [track])

  const canWrite = hasPermission('write:xcep')
  const canUploadKeytab = canWrite && hasPermission('write:kerberos')
  const canForest = canUploadKeytab && hasPermission('read:kerberos')
  const forest = canForest ? {
    onClick: () => setForestOpen(true),
    disabled: !settingsLoaded || pending > 0,
    reason: pending > 0 ? t('xcepWstep.forestWizard.pendingChanges') : null,
  } : null

  return (
    <>
      <WindowsSettingsPanel hasPermission={hasPermission} reloadKey={settingsKey} onLoaded={markLoaded} onPending={setPending} />

      <SettingsGroup legend={t('xcepWstep.profilesTitle')} hint={t('xcepWstep.profilesDescription')} grid={false} wide>
        <WindowsProfileList
          cas={cas}
          canWrite={canWrite}
          reloadKey={reloadKey}
          onEdit={setEditing}
          onCreate={() => setEditing({})}
          forest={forest}
        />
      </SettingsGroup>

      <Modal
        open={Boolean(editing)}
        onClose={() => setEditing(null)}
        title={editing?.id ? t('xcepWstep.editProfile', { name: editing.name }) : t('xcepWstep.addProfile')}
        size="lg"
      >
        {editing && (
          <WindowsProfileEditor
            key={editing.id || 'new'}
            profile={editing.id ? editing : null}
            cas={cas}
            canWrite={canWrite}
            canUploadKeytab={canUploadKeytab}
            onCancel={() => setEditing(null)}
            onSaved={() => { setEditing(null); setReloadKey(k => k + 1) }}
          />
        )}
      </Modal>

      {forestOpen && (
        <WindowsForestWizard cas={cas} hasPermission={hasPermission} resume={forestResume}
          onResume={(patch) => setForestResume((r) => ({ ...r, ...patch }))}
          onClose={() => { setForestOpen(false); setReloadKey(k => k + 1); setSettingsKey(k => k + 1) }} />
      )}
    </>
  )
}
