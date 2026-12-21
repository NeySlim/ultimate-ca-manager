/**
 * The commands the forest wizard gives for the domain controller, a Linux host and a domain member,
 * at the byte: the text played on a Windows Server 2025 controller (WINWIZ pre-bench, section 10).
 */
import fs from 'fs'
import path from 'path'
import { describe, it, expect } from 'vitest'
import { ktpassCommands, ktutilCommands, psQuote, stationCommands } from '../windowsForestCommands'

const BASE = { service: 'HTTP', host: 'ucm.example.com', realm: 'CORP.EXAMPLE', account: 'svc-ucm' }
const URL = 'https://ucm.example.com:8443/ADPolicyProvider_CEP_Kerberos/service.svc'
const texts = (blocks) => blocks.map((b) => b.text)

describe('ktpass, a new account on the domain controller', () => {
  it('ktpass commands are byte exact', () => {
    expect(texts(ktpassCommands(BASE))).toEqual([
      "New-ADUser -Name svc-ucm -SamAccountName svc-ucm -AccountPassword (Read-Host -AsSecureString -Prompt 'Password') -Enabled $true -PasswordNeverExpires $true -CannotChangePassword $true -KerberosEncryptionType AES256",
      'setspn -S HTTP/ucm.example.com svc-ucm',
      'ktpass /out ucm-CORP.EXAMPLE.keytab /princ HTTP/ucm.example.com@CORP.EXAMPLE /mapuser svc-ucm@CORP.EXAMPLE +rndPass /crypto AES256-SHA1 /ptype KRB5_NT_PRINCIPAL',
      'setspn -Q HTTP/ucm.example.com\nGet-ADUser svc-ucm -Properties msDS-KeyVersionNumber,msDS-SupportedEncryptionTypes,userPrincipalName',
    ])
    expect(ktpassCommands(BASE).map((b) => b.id)).toEqual(['account', 'setspn', 'ktpass', 'check'])
  })

  it('takes the host, the realm and the account given, the host in lower case', () => {
    const blocks = texts(ktpassCommands({ service: 'HTTP', host: 'PKI.Lab2.Example', realm: 'LAB2.EXAMPLE', account: 'svc_pki' }))
    expect(blocks[1]).toBe('setspn -S HTTP/pki.lab2.example svc_pki')
    expect(blocks[2]).toContain('/princ HTTP/pki.lab2.example@LAB2.EXAMPLE /mapuser svc_pki@LAB2.EXAMPLE')
    expect(blocks[2]).toContain('/out ucm-LAB2.EXAMPLE.keytab')
  })
})

describe('ktutil, an existing account, from a Linux host', () => {
  it('ktutil commands are byte exact', () => {
    expect(texts(ktutilCommands({ ...BASE, kvno: '2', salt: 'CORP.EXAMPLEsvc-ucm' }))).toEqual([
      'setspn -S HTTP/ucm.example.com svc-ucm\nGet-ADUser svc-ucm -Properties msDS-KeyVersionNumber,msDS-SupportedEncryptionTypes,userPrincipalName',
      'KRB5_TRACE=/dev/stdout kinit svc-ucm@CORP.EXAMPLE < /dev/null | grep -o \'salt "[^"]*"\'',
      'addent -password -p HTTP/ucm.example.com@CORP.EXAMPLE -k 2 -e aes256-cts-hmac-sha1-96 -s CORP.EXAMPLEsvc-ucm',
      'wkt ucm-CORP.EXAMPLE.keytab',
      'quit',
    ])
  })

  it('gives each ktutil prompt its own block, so a copy never pastes the next line as the password', () => {
    const blocks = ktutilCommands({ ...BASE, kvno: '2', salt: 'CORP.EXAMPLEsvc-ucm' })
    expect(blocks.map((b) => b.id)).toEqual(['setspn', 'salt', 'addent', 'wkt', 'quit'])
    for (const id of ['addent', 'wkt', 'quit']) expect(blocks.find((b) => b.id === id).text, id).not.toContain('\n')
  })

  it('leaves out the ktutil block until a kvno and a salt read are valid', () => {
    expect(ktutilCommands({ ...BASE, kvno: '', salt: 'CORP.EXAMPLEsvc-ucm' }).map((b) => b.id)).toEqual(['setspn', 'salt'])
    expect(ktutilCommands({ ...BASE, kvno: '0', salt: 'CORP.EXAMPLEsvc-ucm' })).toHaveLength(2)
    expect(ktutilCommands({ ...BASE, kvno: '2.5', salt: 'CORP.EXAMPLEsvc-ucm' })).toHaveLength(2)
    expect(ktutilCommands({ ...BASE, kvno: '2', salt: '' })).toHaveLength(2)
    for (const salt of ['CORP.EXAMPLE svc', "CORP'svc", 'CORP;svc', 'CORP$svc', 'CORP`svc', 'salt "CORP.EXAMPLEsvc"']) {
      expect(ktutilCommands({ ...BASE, kvno: '2', salt }), salt).toHaveLength(2)
    }
    // The salt of an account through ktpass, its UPN prefix with the slash dropped
    expect(ktutilCommands({ ...BASE, kvno: '3', salt: 'CORP.EXAMPLEHTTPucm.example.com' })[2].text).toContain('-k 3 -e aes256-cts-hmac-sha1-96 -s CORP.EXAMPLEHTTPucm.example.com')
  })
})

describe('the domain member', () => {
  it('verification and Get-Certificate commands are byte exact', () => {
    expect(texts(stationCommands({ service: 'HTTP', host: 'ucm.example.com', url: URL, template: 'Machine' }))).toEqual([
      'klist get HTTP/ucm.example.com',
      'gpupdate /force',
      'certutil -pulse',
      "Get-Certificate -Url https://ucm.example.com:8443/ADPolicyProvider_CEP_Kerberos/service.svc -Template 'Machine' -CertStoreLocation Cert:\\LocalMachine\\My",
    ])
  })

  it('quotes a template name for PowerShell, its apostrophes doubled', () => {
    const [, , , get] = stationCommands({ service: 'HTTP', host: 'ucm.example.com', url: URL, template: "Client Authentication's" })
    expect(get.text).toContain("-Template 'Client Authentication''s' -CertStoreLocation")
    expect(psQuote('it’s')).toBe("'it’’s'")
    expect(stationCommands({ service: 'HTTP', host: 'ucm.example.com', url: URL, template: '' })[3].text).toContain("-Template '<template>'")
  })

  it('composes no Get-Certificate for an address that is no plain https URL', () => {
    for (const url of ['http://ucm.example.com/x', 'https://ucm.example.com/x y', "https://ucm.example.com/x';calc", 'https://ucm.example.com/$(calc)']) {
      expect(stationCommands({ service: 'HTTP', host: 'ucm.example.com', url, template: 'Machine' }).map((b) => b.id), url)
        .toEqual(['klist', 'gpupdate', 'pulse'])
    }
  })
})

describe('what the commands inject', () => {
  it('no command carries a comment line', () => {
    const all = [
      ...ktpassCommands(BASE), ...ktutilCommands({ ...BASE, kvno: '2', salt: 'CORP.EXAMPLEsvc-ucm' }),
      ...stationCommands({ service: 'HTTP', host: 'ucm.example.com', url: URL, template: 'Machine' }),
    ]
    for (const { text } of all) {
      for (const line of text.split('\n')) {
        expect(line.trim().startsWith('#'), line).toBe(false)
        expect(line.trim().startsWith('REM'), line).toBe(false)
        expect(line.trim().startsWith('//'), line).toBe(false)
      }
    }
  })

  it('composes nothing for a realm, a host, an account or a service it would not quote', () => {
    for (const realm of ['CORP EXAMPLE', 'CORP;EXAMPLE', 'CORP`EXAMPLE', 'CORP$EXAMPLE', 'corp.example', 'CORP', '']) {
      expect(ktpassCommands({ ...BASE, realm }), realm).toBeNull()
      expect(ktutilCommands({ ...BASE, realm, kvno: '2', salt: 'X' }), realm).toBeNull()
    }
    expect(ktpassCommands({ ...BASE, host: 'ucm.example.com;calc' })).toBeNull()
    expect(ktpassCommands({ ...BASE, account: 'svc ucm' })).toBeNull()
    expect(ktpassCommands({ ...BASE, account: '-svc' })).toBeNull()
    expect(ktpassCommands({ ...BASE, service: 'HTTP;x' })).toBeNull()
    expect(stationCommands({ service: 'HTTP', host: 'ucm example.com', url: URL, template: 'Machine' })).toBeNull()
  })
})

describe('the admin guide', () => {
  it('step 3 of a forest gives the ktpass commands of the wizard, at the byte', () => {
    const guide = fs.readFileSync(path.resolve(__dirname, '../../../../../docs/ADMIN_GUIDE.md'), 'utf8')
    const step3 = guide.split('\n').find((l) => l.startsWith('3. **Create the service account and register the SPN**'))
    for (const block of ktpassCommands(BASE).filter((b) => b.id !== 'check')) expect(step3, block.id).toContain(`\`${block.text}\``)
    expect(step3).not.toContain('—')
  })
})
