/** The panel of a signing profile: what to fix, what it signs, and its API keys. */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { ActionMenu, Btn, CodeValue, Dock, DockBody, Facts, Pill, RecordList, RecordRow, RowAction, Section } from '../../components/atelier'
import { fact, yesNoState } from '../../components/atelier/facts'
import { TIMESTAMP, certificateName, digestName, fileTypesText, keyRef, signaturesPath, warningText } from '../../lib/codeSigning'
import { dateOf, dateTimeOf } from '../admin/adminDates'
import { Notice } from '../protocols/atelierParts'

const TSA = '/tsa-config?tab=config'

/** The state of a key that no longer signs: past its end, or revoked before it. */
const ended = (key) => (key.expires_at && Date.parse(key.expires_at) <= Date.now() ? 'common.expired' : 'common.revoked')

function KeyRow({ keyRow: k, locale, onRevoke }) {
  const { t } = useTranslation()
  return (
    <RecordRow title={k.name} data-key={k.id}
      meta={[
        k.key_prefix && <span key="prefix" className="mono">{k.key_prefix}…</span>,
        k.expires_at && `\u00a0· ${t('codeSigning.keyUntil', { date: dateOf(k.expires_at, locale) })}`,
      ]}
      extra={<><span className="rl-meta">
        {k.allowed_networks?.length ? <span className="mono">{k.allowed_networks.join(', ')}</span> : t('account.apiKeyAnyAddress')}
        {'\u00a0· '}{k.last_used_at ? t('codeSigning.keyUsed', { date: dateTimeOf(k.last_used_at, locale) }) : t('codeSigning.keyUnused')}
      </span>
      <span className="rl-meta key-reference">{t('codeSigning.reference')} <CodeValue value={keyRef(k)} label={t('codeSigning.keyReference')} /></span>
      <span><Link className="text-link" aria-label={t('codeSigning.keySignatures', { name: k.name })} to={signaturesPath({ key: keyRef(k) })}>{t('codeSigning.itsSignatures')}</Link></span></>}
      badge={!k.usable && <Pill tone="muted" label={t(ended(k))} />}
      action={k.usable && onRevoke && <RowAction aria-label={`${t('common.revoke')} ${k.name}`} onClick={() => onRevoke(k)}>{t('common.revoke')}</RowAction>} />
  )
}

export function ProfileDock({ profile: p, badge, why, actions, busy, onClose }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { certificate } = p
  const name = certificateName(p)
  // `why` already says it
  const warnings = (p.warnings || []).filter((w) => warningText(t, w) !== why)
  const noTimestamp = p.warnings?.some((w) => w.code === 'timestamp_unavailable')
  return (
    <Dock label={t('atelier.detailOf', { name: t('codeSigning.profiles') })} tabsLabel={t('atelier.openItem')} activeKey={p.id}
      tabs={[{ key: p.id, title: p.name, icon: 'code' }]} onClose={onClose}>
      <DockBody icon="code" title={p.name} badge={badge} section="profile" onSection={() => {}}
        sectionsLabel={t('atelier.sectionsOf', { name: p.name })} sections={[['profile', t('atelier.overview')]]}
        actions={actions && <>
          <Btn icon="key" write id="code-signing-new-key" onClick={actions.onNewKey}>{t('codeSigning.newKey')}</Btn>
          <Btn icon={p.enabled ? 'pause' : 'play'} tone={p.enabled ? 'danger' : undefined} write id="code-signing-toggle" disabled={busy || undefined} onClick={actions.onToggle}>
            {t(p.enabled ? 'common.disable' : 'common.enable')}</Btn>
          <ActionMenu label={t('inspector.moreActions', { name: p.name })} name={p.name} items={[
            { id: 'edit', icon: 'edit', label: t('common.edit'), write: true, onClick: actions.onEdit },
            { id: 'delete', icon: 'trash', label: t('common.delete'), danger: true, write: true, onClick: actions.onDelete },
          ]} />
        </>}>
        <div className="module-detail">
          {why && <Notice tone="bad" id="code-signing-why">{why}{noTimestamp && !certificate?.problem && actions && <>{' '}<Link className="text-link" to={TSA}>{t('codeSigning.openTsa')}</Link></>}</Notice>}
          {warnings.map((w) => <Notice key={w.code} tone="warn">{warningText(t, w)}</Notice>)}
          <Section title={t('atelier.properties')}>
            <Facts items={[
              { label: t('common.certificate'), long: true, value: certificate?.id ? <Link className="text-link" to={`/certificates/${certificate.id}`}>{name}</Link> : name },
              fact(t('common.expires'), dateOf(certificate?.valid_to, locale)),
              fact(t('codeSigning.programName'), p.program_name),
              p.program_url && { label: t('codeSigning.programUrl'), value: p.program_url, kind: 'url', long: true },
              [t('codeSigning.fileTypesLabel'), fileTypesText(p.file_types, t)],
              [t('codeSigning.digests'), p.digest_algorithms.map(digestName).join(', ')],
              { label: t('codeSigning.timestamp'), state: yesNoState(t, p[TIMESTAMP]) },
              { label: t('codeSigning.lastHour'), value: t('codeSigning.quotaUse', { count: p.quota_used, quota: p.hourly_quota }),
                sub: <Link className="text-link" id="code-signing-see-signatures" to={signaturesPath({ profile: p.name })}>{t('codeSigning.seeSignatures')}</Link> },
            ]} />
          </Section>
          <Section title={t('codeSigning.keys')}>
            <RecordList label={t('codeSigning.keys')} empty={t('codeSigning.noKey')}>
              {p.keys.map((k) => <KeyRow key={k.id} keyRow={k} locale={locale} onRevoke={actions && actions.mayRevokeKey(k) && actions.onRevokeKey} />)}
            </RecordList>
          </Section>
        </div>
      </DockBody>
    </Dock>
  )
}
