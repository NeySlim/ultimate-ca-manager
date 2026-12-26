/**
 * A page of settings in tabs, each loaded when opened, kept in `?tab=` and, where it holds fields, saved for
 * itself. tabs: [{ id, labelKey, Panel, card }]; the first is the page's own address. `card`: drawn as a section.
 */
import { Suspense, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useSearchParams } from 'react-router'
import { usePermission } from '../../hooks'
import { PageHead, SkeletonPanel, Zone } from '../../components/atelier'
import { ViewSwitch } from '../protocols/atelierParts'
import SaveForm from './SaveForm'
import { fieldById } from './fieldLabels'
import { revealWhenDrawn } from './revealField'

export default function TabbedSettings({ id, title, tabs }) {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const { hash } = useLocation()
  const [params, setParams] = useSearchParams()
  const current = tabs.find((tab) => tab.id === params.get('tab')) || tabs[0]
  const { Panel } = current

  useEffect(() => {
    const field = hash && fieldById(hash.slice(1))
    const root = document.getElementById(`${id}-body`)
    return field && root ? revealWhenDrawn(root, field.id, field.nearIds) : undefined
  }, [id, hash, current.id])

  const content = <Suspense fallback={<SkeletonPanel label={t('common.loading')} />}><Panel hasPermission={hasPermission} /></Suspense>
  return (
    <Zone testId={`${id}-page`}>
      <PageHead title={title} slot />
      <ViewSwitch id={id} label={title} value={current.id} options={tabs.map((tab) => ({ value: tab.id, label: t(tab.labelKey) }))}
        onChange={(tab) => setParams(tab === tabs[0].id ? {} : { tab })}>
        <div className="scroll-view" id={`${id}-body`}>
          <SaveForm key={current.id}>
            {current.card ? <section className="panel settings-section" aria-label={t(current.labelKey)}><div className="settings-body">{content}</div></section> : content}
          </SaveForm>
        </div>
      </ViewSwitch>
    </Zone>
  )
}
