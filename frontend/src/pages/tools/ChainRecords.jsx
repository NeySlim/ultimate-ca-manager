/**
 * The certificates a server sent or a file held, in issuance order: the rows the SSL Checker, the
 * Certificate Decoder and a certificate found by the discovery show.
 */
import { useTranslation } from 'react-i18next'
import { formatDate } from '../../lib/utils'
import { Pill, RecordList, RecordRow } from '../../components/atelier'
import { certName } from './chain'

// The certificate itself first (`first` names it), then the CAs and the others it came with
const roleOf = (c, i, first) => {
  if (i === 0) return first
  if (c.is_ca) return c.self_signed ? 'tools.chainRoleRoot' : 'tools.chainRoleIntermediate'
  return 'tools.chainRoleOther'
}
const STATUS_WORDS = { valid: 'common.valid', expired: 'common.expired' }

export function ChainRecords({ list, label, first = 'tools.chainRoleServer', position = 'tools.chainSentAt' }) {
  const { t } = useTranslation()
  return (
    <RecordList label={label}>
      {list.map((c, i) => (
        <RecordRow key={c.fingerprints?.sha256 || i} title={certName(c)}
          meta={[
            t(roleOf(c, i, first)),
            t('tools.chainIssuedBy', { issuer: c.issuer?.commonName || c.issuer?.organizationName || '?' }),
            t('tools.chainValidUntil', { date: c.not_valid_after && formatDate(c.not_valid_after) }),
            c.presented_index !== i && t(position, { position: c.presented_index + 1 }),
          ].filter(Boolean).join(' · ')}
          badge={<Pill tone={c.status === 'valid' ? 'good' : 'bad'} label={t(STATUS_WORDS[c.status] || 'tools.notYetValid')} />} />
      ))}
    </RecordList>
  )
}
