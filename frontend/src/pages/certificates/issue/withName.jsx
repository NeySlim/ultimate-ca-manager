/** Splits t(key, { name }) around the name, to set it in bold. */
export function withName(t, key, name, params = {}) {
  const marker = '\u0000'
  const parts = String(t(key, { ...params, name: marker })).split(marker)
  return parts.length === 2 ? <>{parts[0]}<strong>{name}</strong>{parts[1]}</> : parts[0]
}
