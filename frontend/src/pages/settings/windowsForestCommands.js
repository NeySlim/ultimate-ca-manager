/**
 * The commands of the forest wizard, one text per block, the same in every language (no comment
 * line): played on a Windows Server 2025 controller before they were written here. Each value
 * injected is validated first, and a block whose value fails is not composed at all.
 */
import { accountNameProblem, normalizeServiceHost, serviceHostProblem } from './windowsForest'

const REALM = /^[A-Z0-9]([A-Z0-9-]*[A-Z0-9])?(\.[A-Z0-9]([A-Z0-9-]*[A-Z0-9])?)+$/
const SERVICE = /^[A-Za-z][A-Za-z0-9-]*$/
const SALT = /^[A-Za-z0-9.\-_/@]+$/
const KVNO = /^[1-9]\d{0,9}$/
// An https URL with nothing a shell or PowerShell would read as more than a word
const PLAIN_HTTPS = /^https:\/\/[A-Za-z0-9.-]+(:\d{1,5})?(\/[A-Za-z0-9._~%/-]*)?$/
// PowerShell reads the typographic single quotes as apostrophes too
const PS_QUOTES = /['‘’‚‛]/g
const CONTROL = /[\u0000-\u001f\u007f]/

export const realmProblem = (realm) => (REALM.test(String(realm ?? '')) ? null : 'realm')
export const kvnoProblem = (kvno) => (KVNO.test(String(kvno ?? '').trim()) ? null : 'kvno')
export const saltProblem = (salt) => (SALT.test(String(salt ?? '').trim()) ? null : 'salt')

/** *value* as a PowerShell single-quoted string. */
export const psQuote = (value) => `'${String(value).replace(PS_QUOTES, (q) => q + q)}'`

// The host, realm, account and service the domain controller blocks carry, or null when one fails
function checked({ service, host, realm, account }) {
  if (!SERVICE.test(String(service ?? '')) || serviceHostProblem(host) || realmProblem(realm) || accountNameProblem(account)) return null
  const h = normalizeServiceHost(host)
  return { spn: `${service}/${h}`, principal: `${service}/${h}@${realm}`, realm, account }
}

const adCheck = (account) => `Get-ADUser ${account} -Properties msDS-KeyVersionNumber,msDS-SupportedEncryptionTypes,userPrincipalName`

/** A new service account, its SPN and its keytab by ktpass, on a domain controller; null when a value fails. */
export function ktpassCommands(values) {
  const v = checked(values)
  if (!v) return null
  return [
    { id: 'account', text: `New-ADUser -Name ${v.account} -SamAccountName ${v.account} -AccountPassword (Read-Host -AsSecureString -Prompt 'Password') -Enabled $true -PasswordNeverExpires $true -CannotChangePassword $true -KerberosEncryptionType AES256` },
    { id: 'setspn', text: `setspn -S ${v.spn} ${v.account}` },
    { id: 'ktpass', text: `ktpass /out ucm-${v.realm}.keytab /princ ${v.principal} /mapuser ${v.account}@${v.realm} +rndPass /crypto AES256-SHA1 /ptype KRB5_NT_PRINCIPAL` },
    { id: 'check', text: `setspn -Q ${v.spn}\n${adCheck(v.account)}` },
  ]
}

/**
 * An existing account: its SPN on the controller, its salt read from the KDC on a Linux host, then
 * its key by ktutil; the ktutil blocks only once a kvno and a salt are valid. Null when a value fails.
 */
export function ktutilCommands({ kvno, salt, ...values }) {
  const v = checked(values)
  if (!v) return null
  const blocks = [
    { id: 'setspn', text: `setspn -S ${v.spn} ${v.account}\n${adCheck(v.account)}` },
    { id: 'salt', text: `KRB5_TRACE=/dev/stdout kinit ${v.account}@${v.realm} < /dev/null | grep -o 'salt "[^"]*"'` },
  ]
  if (!kvnoProblem(kvno) && !saltProblem(salt)) {
    // One block per ktutil prompt: a single copy would hand addent the next line as its password
    blocks.push(
      { id: 'addent', text: `addent -password -p ${v.principal} -k ${String(kvno).trim()} -e aes256-cts-hmac-sha1-96 -s ${String(salt).trim()}` },
      { id: 'wkt', text: `wkt ucm-${v.realm}.keytab` },
      { id: 'quit', text: 'quit' },
    )
  }
  return blocks
}

/** What a domain member runs to check: the ticket, the policy, the pulse, then a direct request. */
export function stationCommands({ service, host, url, template }) {
  if (!SERVICE.test(String(service ?? '')) || serviceHostProblem(host)) return null
  const blocks = [
    { id: 'klist', text: `klist get ${service}/${normalizeServiceHost(host)}` },
    { id: 'gpupdate', text: 'gpupdate /force' },
    { id: 'pulse', text: 'certutil -pulse' },
  ]
  const name = template && !CONTROL.test(template) ? template : '<template>'
  if (PLAIN_HTTPS.test(String(url ?? ''))) {
    blocks.push({ id: 'getCertificate', text: `Get-Certificate -Url ${url} -Template ${psQuote(name)} -CertStoreLocation Cert:\\LocalMachine\\My` })
  }
  return blocks
}
