// The CN of an RFC 4514 distinguished name, or the whole name when it has none
export function commonNameOf(dn) {
  if (!dn) return ''
  const match = /(?:^|,)\s*CN=((?:\\.|[^,])+)/i.exec(dn)
  return match ? match[1].replace(/\\(.)/g, '$1').trim() : dn
}
