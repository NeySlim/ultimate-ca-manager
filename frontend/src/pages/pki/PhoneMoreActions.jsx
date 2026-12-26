/** On a phone a page head keeps its main button only: the others are in its « … » menu. Nothing is drawn on a wider screen. */
import { useTranslation } from 'react-i18next'
import { ActionMenu } from '../../components/atelier'
import { useMobile } from '../../contexts/MobileContext'

/** items: those of ActionMenu, the page head's buttons other than the main one; a disabled one is left out. */
export function PhoneMoreActions({ title, items }) {
  const { t } = useTranslation()
  const { isMobile } = useMobile()
  if (!isMobile) return null
  return <ActionMenu label={t('atelier.pageActions', { name: title })} name={title} items={items.filter((a) => a && !a.disabled)} />
}

export default PhoneMoreActions
