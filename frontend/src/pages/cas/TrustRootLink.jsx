import { useTranslation } from 'react-i18next'
import { guideHref } from '../../navigation/guide'

/** The guide's page on installing a root on devices, in a tab of its own. */
export function TrustRootLink() {
  const { t } = useTranslation()
  return (
    <a className="text-link" href={guideHref('cas', 'cas-have-the-root-trusted')} target="_blank" rel="noopener noreferrer" data-testid="trust-root-link">
      {t('cas.trustRoot')}
    </a>
  )
}
