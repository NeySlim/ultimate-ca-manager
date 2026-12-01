/** The post-quantum chip of a certificate's or a request's heading, the one an authority's heading shows (CAMarks). */
import { Icon } from '../../components/atelier'
import { isPostQuantum } from '../../lib/keyAlgorithms'

export function PostQuantumMark({ item, t }) {
  if (!item?.post_quantum && !isPostQuantum(item?.key_type)) return null
  return (
    <span className="chip" data-mark="pq" data-testid="post-quantum-badge" title={t('common.postQuantumHint')}>
      <Icon name="key" />{t('common.postQuantum')}
    </span>
  )
}
