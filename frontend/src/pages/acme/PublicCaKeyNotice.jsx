/** Beside the choice of a key type public CAs generally refuse; the choice stays open, a private CA may take it. */
import { useTranslation } from 'react-i18next'
import { Icon } from '../../components/atelier'
import { isBrainpool, isPostQuantum } from '../../lib/keyAlgorithms'

export default function PublicCaKeyNotice({ label }) {
  const { t } = useTranslation()
  if (!isBrainpool(label) && !isPostQuantum(label)) return null
  return <small className="brainpool" role="note"><Icon name="warning" /><span>{t('acme.publicCaKeyWarning')}</span></small>
}
