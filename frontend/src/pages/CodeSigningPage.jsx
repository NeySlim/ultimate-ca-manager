/** Code signing: the profiles a CI signs with, and the journal of what each key signed. */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'
import { Btn, LoadCause, LoadError, PageHead, Zone } from '../components/atelier'
import { usePermission } from '../hooks'
import { codeSigningService } from '../services'
import { titleKey } from '../navigation/registry'
import { ViewSwitch } from './protocols/atelierParts'
import { DockSlot, DockSlotProvider } from './protocols/dockSlot'
import ProfileForm from './codeSigning/ProfileForm'
import ProfilesView from './codeSigning/ProfilesView'
import SignaturesView from './codeSigning/SignaturesView'

const VIEWS = [['profiles', 'codeSigning.profiles'], ['signatures', 'codeSigning.signatures']]

export default function CodeSigningPage() {
  const { t } = useTranslation()
  const { canWrite } = usePermission()
  const writable = canWrite('code_signing')
  const [params, setParams] = useSearchParams()
  const view = params.get('tab') === 'signatures' ? 'signatures' : 'profiles'
  const [profiles, setProfiles] = useState([])
  const [failure, setFailure] = useState(null)
  const [loading, setLoading] = useState(true)
  // The form open over the page: {} creates, { profile } edits
  const [form, setForm] = useState(null)

  // An answer older than the last request sent is dropped
  const turn = useRef(0)
  const reload = useCallback(async () => {
    const mine = ++turn.current
    try {
      const { data } = await codeSigningService.getProfiles()
      if (mine !== turn.current) return
      setProfiles(data || [])
      setFailure(null)
    } catch (error) {
      if (mine === turn.current) setFailure(error)
    } finally {
      if (mine === turn.current) setLoading(false)
    }
  }, [])
  useEffect(() => { reload() }, [reload])

  const known = !loading && !failure
  return (
    <DockSlotProvider>
      <Zone dock={<DockSlot />}>
        <PageHead title={t(titleKey('code-signing'))}
          actions={writable && view === 'profiles' && profiles.length > 0
            && <Btn tone="primary" icon="plus" id="code-signing-new" onClick={() => setForm({})}>{t('codeSigning.newProfile')}</Btn>} />
        <ViewSwitch id="code-signing-view" label={t('protocols.view')} value={view}
          onChange={(v) => setParams(v === 'profiles' ? {} : { tab: v }, { replace: true })}
          options={VIEWS.map(([value, label]) => ({ value, label: t(label), count: value === 'profiles' && known ? profiles.length : undefined }))}>
          {view === 'signatures' ? <SignaturesView profiles={profiles} />
            : <ProfilesView profiles={profiles} loading={loading} writable={writable} onReload={reload} onCreate={() => setForm({})} onEdit={(profile) => setForm({ profile })}
              error={failure && <LoadError id="code-signing" title={t('codeSigning.loadFailed')} cause={<LoadCause error={failure} />} onRetry={reload} />} />}
        </ViewSwitch>
      </Zone>
      {form && writable && <ProfileForm profile={form.profile} onClose={() => setForm(null)}
        onSaved={(saved) => { setForm(null); reload(); if (!form.profile && saved?.id) setParams({ item: String(saved.id) }) }} />}
    </DockSlotProvider>
  )
}
