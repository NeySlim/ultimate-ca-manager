/**
 * The CA/Browser Forum validation type of a certificate (#477): its short name (DV, OV, IV, EV) as
 * text, the translated name and the policy OID in the tooltip. Read, never a row colour.
 */
import { VALIDATION_TYPES } from '../../lib/templateExtensions'

const OIDS = Object.fromEntries(VALIDATION_TYPES.map((v) => [v.key, v.oid]))

export function ValidationTypeMark({ item, t }) {
  const kind = item?.validation_type
  if (!OIDS[kind]) return null
  const hint = t('certificates.validationTypeHint', { label: t(`templates.validation.types.${kind}`), oid: OIDS[kind] })
  // Read after the short name: the name alone, not the short name again
  const spoken = t('certificates.validationTypeHint', { label: t(`templates.validation.names.${kind}`), oid: OIDS[kind] })
  return (
    <span className="chip" data-mark="validation" data-validation={kind} data-testid="validation-type-badge" title={hint}>
      {t(`templates.validation.short.${kind}`)}<span className="sr-only">{` (${spoken})`}</span>
    </span>
  )
}

export default ValidationTypeMark
