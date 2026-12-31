/**
 * The CA a certification chain lacks (« chain_gap » of the API): said before an export, after a direct
 * download, and in the outcome of a deployment, with the same words.
 */
import { titleKey } from '../navigation/registry'
import { commonNameOf } from './distinguishedName'

/** The gap the headers of an exported file tell, null when its chain is complete or was not asked for. */
export function chainGapOf(headers) {
  const position = headers?.get?.('x-chain-incomplete')
  if (position !== 'direct' && position !== 'upper') return null
  const sent = headers.get('x-chain-missing-issuer') || ''
  try {
    return { position, missing_issuer: decodeURIComponent(sent) }
  } catch {
    return { position, missing_issuer: sent }
  }
}

/** The sentence: which CA is missing, whether it matters, where to import it. */
export function chainGapText(gap, t) {
  if (gap.position === 'not-built') return t('export.chainGap.notBuilt')
  const name = commonNameOf(gap.missing_issuer)
  // The page whose Import is open to whoever may add a CA, « Import and export » being the administrator's
  const page = t(titleKey('cas'))
  return gap.position === 'direct' ? t('export.chainGap.direct', { name, page }) : t('export.chainGap.upper', { name, page })
}

/** After a download no dialog announced: the client sets blob.chainGap from the headers. */
export function warnChainGap(blob, t, showWarning) {
  if (blob?.chainGap) showWarning(chainGapText(blob.chainGap, t))
}
