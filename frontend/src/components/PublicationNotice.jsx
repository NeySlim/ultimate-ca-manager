/** A revocation clients do not learn yet: what stops it, then what to do. Nothing once it is published. */
import { useTranslation } from 'react-i18next'
import { Icon } from './atelier'
import { publicationNotice } from '../lib/revocationPublication'

export function PublicationNotice({ publication }) {
  const { t } = useTranslation()
  const notice = publicationNotice(publication, t)
  if (!notice) return null
  return (
    <div className={notice.status === 'partial' ? 'notice warn' : 'notice bad'} role="note" data-testid="publication-notice" data-cause={publication.cause}>
      <Icon name="warning" /><span>{notice.text} {notice.todo}</span>
    </div>
  )
}
