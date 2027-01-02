/** The DNS-01 records of an order as lines of a BIND zone file, for a DNS that UCM does not write to. */

// The names come from the CA: nothing but a plain DNS name or a base64url value may become a zone line
const NAME = /^[a-z0-9_-]+(\.[a-z0-9_-]+)+$/i
const VALUE = /^[\w-]+$/
const TTL = 300

/** One TXT line per record, '' when there is none or when one of them is not plain. */
export function zoneRecords(challenges) {
  const records = Object.values(challenges || {}).map((data) => [data?.dns_txt_name || data?.record_name, data?.dns_txt_value || data?.record_value])
  if (!records.length || !records.every(([name, value]) => NAME.test(name || '') && VALUE.test(value || ''))) return ''
  return [...new Set(records.map(([name, value]) => `${name}. ${TTL} IN TXT "${value}"\n`))].join('')
}
