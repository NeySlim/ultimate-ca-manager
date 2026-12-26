/** The detail of a SCEP profile, and of the default address the server settings define. */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { ActionMenu, Btn, Dock, DockBody, Facts, Icon, Pill, Section } from '../../components/atelier'
import { copyRow, fact, yesNoState } from '../../components/atelier/facts'
import { usePermission } from '../../hooks'
import { serialHex } from '../../lib/certificateDetail'
import { stateLabel } from '../../lib/stateLabel'
import { dateTimeOf } from '../admin/adminDates'
import { Notice } from '../protocols/atelierParts'
import CaChallenge from './CaChallenge'
import { ciscoSnippet } from './scepValues'

const RA_TONES = { valid: 'good', expired: 'muted', revoked: 'bad' }

/** The frame both docks share: one section, its actions. */
function ProfileFrame({ profile, badge, onClose, actions, children }) {
  const { t } = useTranslation()
  return (
    <Dock label={t('atelier.detailOf', { name: 'SCEP' })} tabsLabel={t('atelier.openItem')} activeKey={profile.id}
      tabs={[{ key: profile.id, title: profile.name, icon: 'globe' }]} onClose={onClose}>
      <DockBody icon="globe" title={profile.name} badge={badge} section="profile" onSection={() => {}}
        sectionsLabel={t('atelier.sectionsOf', { name: profile.name })} sections={[['profile', t('scep.tabs.profile')]]} actions={actions}>
        <div className="module-detail">{children}</div>
      </DockBody>
    </Dock>
  )
}

export function ProfileDock({ profile, badge, busy, actions, onClose }) {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const canEdit = hasPermission('write:scep')
  const p = profile
  const { onToggle, onRotate, onEdit, onValues, onDelete, onRenewRa } = actions
  const challenge = p.intune_enabled ? t('scep.challengeIntune') : p.challenge_set ? t('scep.challengeHidden') : null
  return (
    <ProfileFrame profile={p} badge={badge} onClose={onClose} actions={canEdit && <>
      <Btn icon="edit" id="scep-edit" write onClick={onEdit}>{t('common.edit')}</Btn>
      <Btn icon="file" id="scep-values" onClick={onValues}>{t('scep.wizard.valuesAction')}</Btn>
      <ActionMenu label={t('inspector.moreActions', { name: p.name })} name={p.name} items={[
        !p.intune_enabled && { id: 'rotate', icon: 'refresh', label: t('scep.rotate'), write: true, onClick: onRotate },
        { id: 'toggle', icon: p.enabled ? 'pause' : 'play', label: t(p.enabled ? 'scep.disable' : 'scep.enable'), write: true, disabled: busy, onClick: onToggle },
        { id: 'delete', icon: 'trash', label: t('common.delete'), danger: true, write: true, onClick: onDelete },
      ]} />
    </>}>
      <Section title={t('scep.sections.enrollment')}>
        <Facts items={[
          copyRow(t('scep.enrollmentUrl'), p.url, 'url'),
          challenge ? [t('scep.challenge'), challenge] : { label: t('scep.challenge'), absent: t('scep.challengeNone') },
        ]} />
        {p.enrollment_blocked && <Notice tone="bad" id="scep-profile-blocked">{t('scep.enrollmentRefusedNotice')}</Notice>}
      </Section>
      <Section title={t('scep.sections.issuance')}>
        <Facts items={[
          [t('scep.columns.ca'), p.ca_name || p.ca_refid || '—'],
          fact(t('scep.columns.template'), p.template_name, { absent: t('scep.noTemplate') }),
          { label: 'Intune', state: yesNoState(t, p.intune_enabled) },
          { label: t('scep.autoApprove'), state: yesNoState(t, p.auto_approve) },
          { label: t('scep.raEnabled'), state: yesNoState(t, p.ra_enabled) },
        ]} />
        {p.description && <Notice>{p.description}</Notice>}
      </Section>
      {p.ra_enabled && <RaSection profile={p} onRenew={canEdit ? onRenewRa : undefined} busy={busy} />}
    </ProfileFrame>
  )
}

function RaSection({ profile, onRenew, busy }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { hasPermission } = usePermission()
  const { ra_certificate: ra, previous_ra_certificate: previous } = profile
  return (
    <Section title={t('scep.sections.ra')}>
      {!ra && <Notice>{t('scep.raNotIssued')}</Notice>}
      {(ra || previous) && (
        <Facts items={[
          ...(ra ? [
            [t('common.subject'), ra.subject],
            copyRow(t('common.serialNumber'), serialHex(ra.serial_number), 'hex'),
            copyRow(t('scep.raThumbprint'), ra.thumbprint_sha256, 'hex'),
            fact(t('common.validUntil'), dateTimeOf(ra.valid_to, locale)),
            [t('atelier.state'), <Pill key="ra-state" label={stateLabel(t, ra.status)} tone={RA_TONES[ra.status] || 'muted'} />],
          ] : []),
          previous && {
            label: t('scep.raPrevious'), value: serialHex(previous.serial_number), kind: 'hex',
            sub: t('scep.raPreviousUntil', { date: dateTimeOf(previous.valid_to, locale) }),
          },
        ]} />
      )}
      <div className="actions">
        {ra && hasPermission('read:certificates') && (
          <Link className="btn quiet" to={`/certificates?item=${ra.id}`}><Icon name="cert" />{t('common.viewCertificate')}</Link>
        )}
        {onRenew && <Btn icon="refresh" id="scep-ra-renew" write disabled={busy || undefined} onClick={onRenew}>{t('scep.raRenew')}</Btn>}
      </div>
    </Section>
  )
}

/** The address without a profile name: one CA, its own challenge, the rules of the settings. */
export function DefaultProfileDock({ profile, badge, onClose, onSettings, onChanged }) {
  const { t } = useTranslation()
  const p = profile
  return (
    <ProfileFrame profile={p} badge={badge} onClose={onClose}
      actions={<Btn icon="settings" id="scep-default-settings" onClick={onSettings}>{t('common.settings')}</Btn>}>
      <Section title={t('scep.sections.enrollment')}>
        <CaChallenge caId={p.ca_id} onChanged={onChanged} lead={[copyRow(t('scep.enrollmentUrl'), p.url, 'url')]} />
        {p.enrollment_blocked && <Notice tone="bad" id="scep-profile-blocked">{t('scep.enrollmentRefusedNotice')}</Notice>}
      </Section>
      <Section title={t('scep.sections.issuance')}>
        <Facts items={[[t('scep.columns.ca'), p.ca_name], { label: t('scep.autoApprove'), state: yesNoState(t, p.auto_approve) }]} />
      </Section>
      <Section title={t('scep.ciscoExample')}><pre className="code-preview">{ciscoSnippet(p.url)}</pre></Section>
    </ProfileFrame>
  )
}
