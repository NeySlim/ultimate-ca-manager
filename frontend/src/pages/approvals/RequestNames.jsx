/** Every name a request asks for, of any type; first those the policy that holds it covers. */
import { useTranslation } from 'react-i18next'
import { Icon, Pill, RecordList, RecordRow, Section } from '../../components/atelier'
import { nameLine } from './approvalModel'

const NAMES_STEP = 100
const UNPROVEN_SHOWN = 5

/** An ACME request whose domain is auto-approved: the names no challenge proved, said before the decision. */
export function UnprovenNames({ names = [] }) {
  const { t } = useTranslation()
  if (!names.length) return null
  const shown = names.slice(0, UNPROVEN_SHOWN).map((n) => n.replace(/^DNS:/, '')).join(', ')
  const rest = names.length - UNPROVEN_SHOWN
  return (
    <div className="notice warn" style={{ marginTop: 12 }} data-testid="approval-unproven-names"><Icon name="warning" />
      <span style={{ overflowWrap: 'anywhere' }}>{t('approvals.work.detail.unprovenNames', { names: rest > 0 ? `${shown} ${t('bulk.andMore', { count: rest })}` : shown })}</span>
    </div>
  )
}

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
