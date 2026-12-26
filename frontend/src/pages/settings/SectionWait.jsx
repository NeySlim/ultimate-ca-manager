import { useTranslation } from 'react-i18next'
import { LoadCause, LoadError, SkeletonPanel } from '../../components/atelier'

/** What a section, or a group of it (`id`), shows before its settings are read: its skeleton, or why the read failed and Retry. */
export default function SectionWait({ id = 'settings', error, onRetry }) {
  const { t } = useTranslation()
  if (!error) return <SkeletonPanel label={t('settings.loadingSettings')} />
  return <LoadError id={id} title={t('messages.errors.loadFailed.settings')} cause={<LoadCause error={error} />} onRetry={() => onRetry()} />
}
