/** Two self-signed certificates, one with the codeSigning usage, and the answers of the API around them. */
export const SIGNING_PEM = `-----BEGIN CERTIFICATE-----
MIIBtTCCAVqgAwIBAgIUDrNgVzNmmL2o3IE1qMckOzUhOJowCgYIKoZIzj0EAwIw
JTEjMCEGA1UEAwwaQWNtZSBTb2Z0d2FyZSBDb2RlIFNpZ25pbmcwHhcNMjcwMTAx
MjMwNTEyWhcNMzYxMjI5MjMwNTEyWjAlMSMwIQYDVQQDDBpBY21lIFNvZnR3YXJl
IENvZGUgU2lnbmluZzBZMBMGByqGSM49AgEGCCqGSM49AwEHA0IABDleE4CkZWaI
rJRB52NDTxXhZsDW7l0rf8ZFhGDPRVYdntOuFfUt6p7GF2NCWWyrwHafyzHnCj52
NBfveKzTsUGjaDBmMB0GA1UdDgQWBBSZbvl1m38QtlJLn8I5B+AwxtXrPjAfBgNV
HSMEGDAWgBSZbvl1m38QtlJLn8I5B+AwxtXrPjAPBgNVHRMBAf8EBTADAQH/MBMG
A1UdJQQMMAoGCCsGAQUFBwMDMAoGCCqGSM49BAMCA0kAMEYCIQCxSQY0Rq1H32lo
S70hL/gblmN/r+jet0xuM1JJcRz7CAIhAJjqyTdEBaern9KJffGN6FGIHvEkD2so
TKyEZqCii6Yw
-----END CERTIFICATE-----
`
export const WEB_PEM = `-----BEGIN CERTIFICATE-----
MIIBnTCCAUSgAwIBAgIUG/xcfOWN9H0Z8VssDhUxu3A4poYwCgYIKoZIzj0EAwIw
GjEYMBYGA1UEAwwPd3d3LmV4YW1wbGUuY29tMB4XDTI3MDEwMTIzMDUxMloXDTM2
MTIyOTIzMDUxMlowGjEYMBYGA1UEAwwPd3d3LmV4YW1wbGUuY29tMFkwEwYHKoZI
zj0CAQYIKoZIzj0DAQcDQgAEa9uOb6KNJimFKGGAxQexpGwUqf15k1rpo+lotpeh
fs4wPWIf42SKcR8wA7lk5jpt6Ga2thj/j1adhQqujOyWt6NoMGYwHQYDVR0OBBYE
FK6HP9k6G4K15sOvoTo3tZpth3zNMB8GA1UdIwQYMBaAFK6HP9k6G4K15sOvoTo3
tZpth3zNMA8GA1UdEwEB/wQFMAMBAf8wEwYDVR0lBAwwCgYIKwYBBQUHAwEwCgYI
KoZIzj0EAwIDRwAwRAIgMXAQwL8n3jV+QL1gvpGH6C0BZkIUbDdVA16gJgtns0EC
IDn5La67b6ZWVAfbvwRLvg1+OCZ0bC6YGFbWfi9IoSOD
-----END CERTIFICATE-----
`

export const signingCertificate = (extra = {}) => ({
  id: 12, refid: 'cs-1', descr: 'Acme Software Code Signing', common_name: 'Acme Software Code Signing', subject: 'CN=Acme Software Code Signing', key_type: 'EC P-256',
  valid_to: '2029-01-01T00:00:00Z', has_private_key: true, revoked: false, archived: false, status: 'valid', serial_number: '4242', thumbprint_sha256: 'AB:CD', pem: SIGNING_PEM, ...extra,
})
export const webCertificate = (extra = {}) => signingCertificate({ id: 13, refid: 'web-1', descr: 'www.example.com', common_name: 'www.example.com', pem: WEB_PEM, ...extra })

/** What names the key of the samples for good. */
export const REFERENCE = '5f0c2a52-7d1e-4c55-9a53-0e6f4b1c2d3e'
export const key = (extra = {}) => ({
  id: 31, key_reference: REFERENCE, name: 'Release pipeline', key_prefix: 'ucm_ab12', allowed_networks: ['192.0.2.0/24'], owner: 'admin', owner_id: 1, usable: true,
  created_at: '2026-12-01T00:00:00Z', expires_at: '2099-03-01T00:00:00Z', last_used_at: null, ...extra,
})
export const profile = (extra = {}) => ({
  id: 5, name: 'Releases', certificate_refid: 'cs-1',
  certificate: { id: 12, refid: 'cs-1', name: 'Acme Software Code Signing', subject: 'CN=Acme', serial_number: '4242', valid_to: '2029-01-01T00:00:00Z', problem: null },
  digest_algorithms: ['sha256'], file_types: ['pe', 'msi'], program_name: 'Acme Studio', program_url: null, timestamp: true, hourly_quota: 60, enabled: true,
  quota_used: 12, keys: [key()], warnings: [], ...extra,
})
export const signature = (extra = {}) => ({
  id: 90, state: 'signed', profile_id: 5, profile_name: 'Releases', key_reference: REFERENCE, key_name: 'Release pipeline', key_prefix: 'ucm_ab12', username: 'admin', client_ip: '192.0.2.8', file_type: 'pe',
  digest_algorithm: 'sha256', digest: 'ab'.repeat(32), file_name: 'setup.exe', file_name_verified: false, certificate_refid: 'cs-1', certificate_serial: '4242', certificate_sha256: 'cd'.repeat(32),
  requested_at: '2026-12-20T10:00:00Z', completed_at: '2026-12-20T10:00:01Z', timestamp_serial: '9', timestamp_time: '2026-12-20T10:00:01Z', ...extra,
})
