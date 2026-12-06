/**
 * The mark of a certificate under a revoked CA (#479): its own state stands, its chain no longer
 * validates. Red text beside the state, the CA and its revocation date in the tooltip and read aloud.
 */
import { Icon } from '../../components/atelier'
import { chainRevocation } from '../../lib/certificateDetail'
import { chainRevocationText } from './chainRevocationText'

export function ChainRevokedMark({ cert, t }) {
  const rev = chainRevocation(cert)
  if (!rev) return null
  const hint = chainRevocationText(rev, t)
  return (
    <span className="chip bad chain-revoked-mark" data-testid="chain-revoked-mark" data-chain={rev.status} title={hint}>
      <Icon name="warning" />{t(rev.status === 'broken' ? 'certificates.chainRevoked.markBroken' : 'certificates.chainRevoked.mark')}
      <span className="sr-only">{`: ${hint}`}</span>
    </span>
  )
}

export default ChainRevokedMark
