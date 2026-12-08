/**
 * DN tokens (CN, C, ST, L, O, OU) for subject-field labels: one table, so a
 * locale keeps the attribute's name and never the token, and a repeated token
 * like "OU (OU)" cannot come back. Not to merge with the DN_SHORT table of
 * lib/utils.js: that one serializes a DN by RFC 4514 (X.500 long names as
 * keys, emailAddress→E), this one decorates UI labels (common.* keys).
 */
export const DN_TOKENS = {
  commonName: 'CN',
  country: 'C',
  state: 'ST',
  locality: 'L',
  organization: 'O',
  orgUnit: 'OU',
}

/** Label of a subject field: the common.* translation plus its token, e.g. "Country (C)". */
export function dnLabel(t, attr) {
  const token = DN_TOKENS[attr]
  if (!token) throw new Error(`Unknown DN attribute: ${attr}`)
  return `${t(`common.${attr}`)} (${token})`
}
