/** What a certification chain lacks, said before it leaves: a warning when the issuer itself is missing,
 *  or the chain could not be built, a plain note when only a CA above it is. Nothing without a gap. */
import { useTranslation } from 'react-i18next'
import { Notice } from './atelier/Form'
import { chainGapText } from '../lib/chainGap'

export function ChainGapNotice({ gap, id }) {
  const { t } = useTranslation()
  if (!gap) return null
  return (
    <Notice id={id} role="status" tone={gap.position === 'upper' ? undefined : 'warn'}>
      <span title={gap.missing_issuer}>{chainGapText(gap, t)}</span>
    </Notice>
  )
}
