/** A page the account may not open: what it lacks and the way back, nothing about what the page holds. */
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigate } from 'react-router'
import { EmptyBlock, PageHead, Zone } from './atelier'
import { moduleForPath } from '../navigation/registry'

/** permission: the right the route asks for; none for a page of administrators. */
export function ForbiddenPage({ permission }) {
  const { t } = useTranslation()
  const { pathname, key } = useLocation()
  const navigate = useNavigate()
  const mod = moduleForPath(pathname)
  // The first entry of the tab has no page of the console behind it
  const behind = key !== 'default'
  return (
    <Zone testId="forbidden-page">
      <PageHead title={mod ? t(mod.labelKey) : t('common.noAccess')} />
      <EmptyBlock id="forbidden" icon="lock" title={t('forbiddenPage.title')}
        text={permission ? t('forbiddenPage.permission', { permission }) : t('forbiddenPage.admin')}
        action={[
          behind && { label: t('common.back'), icon: 'left', onClick: () => navigate(-1) },
          { label: t('forbiddenPage.home'), icon: 'right', to: '/' },
        ].filter(Boolean)} />
    </Zone>
  )
}
