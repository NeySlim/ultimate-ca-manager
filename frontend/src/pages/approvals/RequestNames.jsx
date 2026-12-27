/** Every name a request asks for, of any type; first those the policy that holds it covers. */
import { useTranslation } from 'react-i18next'
import { Pill, RecordList, RecordRow, Section } from '../../components/atelier'
import { nameLine } from './approvalModel'

const NAMES_STEP = 100

export function RequestNames({ id, names = [], covered = [], policy, titleKey = 'approvals.work.detail.names', children }) {
  const { t } = useTranslation()
  if (!names.length) return null
  const marked = new Set(covered)
  const ordered = [...names.filter((n) => marked.has(n)), ...names.filter((n) => !marked.has(n))]
  const title = t(titleKey, { total: names.length })
  return (
    <Section title={title}>
      {marked.size > 0 && policy && <p className="muted small" data-testid="approval-names-note">{t('approvals.work.detail.nameCoveredNote', { policy })}</p>}
      <RecordList key={id} label={title} step={NAMES_STEP}>
        {ordered.map((n) => (
          <RecordRow key={n} title={nameLine(n, t)} data-name={n}
            badge={marked.has(n) ? <Pill label={t('approvals.work.detail.nameCovered')} tone="warn" />
              : marked.size > 0 && <Pill label={t('approvals.work.detail.nameNotCovered')} tone="muted" />} />
        ))}
      </RecordList>
      {children}
    </Section>
  )
}
