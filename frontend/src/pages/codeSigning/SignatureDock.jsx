/** One line of the journal, whole: the file as the CI declared it, who asked, with what it was signed. */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Dock, DockBody, Facts, Section } from '../../components/atelier'
import { copyRow, fact } from '../../components/atelier/facts'
import { MAYBE, certificateName, digestName, fileTypesText, keyRef, profilePath } from '../../lib/codeSigning'
import { serialHex } from '../../lib/certificateDetail'
import { dateTimeOf } from '../admin/adminDates'
import { Notice } from '../protocols/atelierParts'

/** `profile`: the one that uses this certificate now; `known`: the profile of the line still exists. */
export function SignatureDock({ signature: s, profile, known, title, badge, onClose }) {
  const { t, i18n } = useTranslation()
  const at = (v) => dateTimeOf(v, i18n?.language || 'en')
  return (
    <Dock label={t('atelier.detailOf', { name: t('codeSigning.signatures') })} tabsLabel={t('atelier.openItem')} activeKey={s.id} tabs={[{ key: s.id, title, icon: 'file' }]} onClose={onClose}>
      <DockBody icon="file" title={title} badge={badge} section="signature" onSection={() => {}} sectionsLabel={t('atelier.sectionsOf', { name: title })} sections={[['signature', t('atelier.overview')]]}>
        <div className="module-detail">
          {s.state === MAYBE && <Notice tone="warn">{t('codeSigning.pendingText')}</Notice>}
          <Section title={t('codeSigning.file')}>
            <Facts items={[
              { ...fact(t('codeSigning.declaredName'), s.file_name, { absent: t('codeSigning.unnamedFile') }), ...(s.file_name && { sub: t('codeSigning.notVerified') }) },
              [t('common.type'), fileTypesText([s.file_type], t)],
              copyRow(t('codeSigning.digestOf', { algorithm: digestName(s.digest_algorithm) }), s.digest, undefined, { long: true }),
            ]} />
          </Section>
          <Section title={t('codeSigning.signature')}>
            <Facts items={[
              [t('codeSigning.date'), at(s.requested_at)],
              [t('codeSigning.profile'), known ? <Link key="p" className="text-link" to={profilePath(s.profile_id)}>{s.profile_name}</Link> : s.profile_name],
              fact(t('codeSigning.key'), [s.key_name, s.key_prefix && `${s.key_prefix}…`].filter(Boolean).join(' · ')),
              copyRow(t('codeSigning.keyReference'), keyRef(s), undefined, { long: true }),
              fact(t('codeSigning.keyOwner'), s.username),
              fact(t('codeSigning.sentFrom'), s.client_ip),
              s.timestamp_time ? [t('codeSigning.timestamp'), at(s.timestamp_time)] : { label: t('codeSigning.timestamp'), absent: s.state === MAYBE ? '—' : t('codeSigning.noTimestamp') },
            ]} />
          </Section>
          <Section title={t('common.certificate')}>
            <Facts items={[
              profile?.certificate?.id && [t('common.name'), <Link key="c" className="text-link" to={`/certificates/${profile.certificate.id}`}>{certificateName(profile)}</Link>],
              copyRow(t('common.serialNumber'), serialHex(s.certificate_serial), 'hex', { long: true }),
              copyRow('SHA-256', s.certificate_sha256?.toUpperCase().match(/.{2}/g)?.join(':'), 'hex', { long: true }),
            ]} />
          </Section>
        </div>
      </DockBody>
    </Dock>
  )
}
