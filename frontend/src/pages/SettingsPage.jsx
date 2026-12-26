/**
 * Settings: one section per screen, kept in `?tab=`, loaded when it is opened and saved for itself.
 * A link may name a field (`#set-<key>`): it is shown and takes the focus.
 */
import { Suspense, useEffect, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, useLocation, useNavigate, useSearchParams } from 'react-router'
import { usePermission } from '../hooks'
import { PageHead, SkeletonPanel, Zone, jumpTo } from '../components/atelier'
import { SettingsFrame, SettingsJump, SettingsLayout, SettingsToc } from '../components/atelier/SettingsView'
import { DockSlot, DockSlotProvider } from './protocols/dockSlot'
import SaveForm from './settings/SaveForm'
import SettingsSearch from './settings/SettingsSearch'
import { SECTION_GROUPS, movedTo, sectionHref } from './settings/sections'
import { fieldById } from './settings/fieldLabels'
import { revealWhenDrawn } from './settings/revealField'
import { titleKey } from '../navigation/registry'

export default function SettingsPage() {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const navigate = useNavigate()
  const { hash } = useLocation()
  const [params] = useSearchParams()
  const asked = params.get('tab') || params.get('section')
  const moved = asked && movedTo(asked, params)

  const allowed = (s) => !s.permission || hasPermission(s.permission)
  const ids = SECTION_GROUPS.flatMap((g) => g.sections.filter(allowed).map((s) => s.id)).join()
  const known = useMemo(() => SECTION_GROUPS.flatMap((g) => g.sections.filter((s) => ids.split(',').includes(s.id)).map((s) => ({ ...s, group: g.labelKey }))), [ids])
  const current = known.find((s) => s.id === asked) || known[0]
  const sections = known.map((s) => ({ id: s.id, label: t(s.labelKey), icon: s.icon, group: t(s.group) }))
  const { Panel } = current

  // A link that names a section, or a section picked here: its title takes the focus; a field named takes it instead
  const arriving = useRef(true)
  useEffect(() => {
    const first = arriving.current
    arriving.current = false
    if (moved) return undefined
    const field = hash && fieldById(hash.slice(1))
    const root = document.getElementById(`set-sec-${current.id}`)
    if (field && root) return revealWhenDrawn(root, field.id, field.nearIds)
    if (!first || asked) jumpTo(current.id, { quiet: first })
    return undefined
  }, [current.id, hash, moved]) // eslint-disable-line react-hooks/exhaustive-deps

  if (moved) return <Navigate to={`${moved}${hash}`} replace />
  const open = (id) => { if (id !== current.id) navigate(sectionHref(id)) }
  const label = t(current.labelKey)
  return (
    // A section's inspector (the scheduler's tasks) is drawn where the zone draws its dock
    <DockSlotProvider>
      <Zone testId="settings-page" dock={<DockSlot />}>
        <PageHead title={t(titleKey('settings'))} actions={<SettingsSearch sections={known} />} />
        <SettingsLayout toc={<SettingsToc label={t('settings.tocLabel')} sections={sections} current={current.id} hrefFor={sectionHref} onJump={open} />}>
          <SettingsJump sections={sections} current={current.id} onJump={open} />
          <SaveForm key={current.id}>
            <SettingsFrame id={current.id} label={label}>
              <Suspense fallback={<SkeletonPanel label={t('settings.loadingSettings')} />}><Panel hasPermission={hasPermission} /></Suspense>
            </SettingsFrame>
          </SaveForm>
        </SettingsLayout>
      </Zone>
    </DockSlotProvider>
  )
}
