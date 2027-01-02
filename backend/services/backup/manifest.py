"""What a backup carries, declared once.

The rule this file exists to enforce is that **a column is exported unless
someone wrote down why it is not**. The export used to be twenty-seven
hand-written dictionaries, so a column added to a model was simply absent
from every archive written afterwards, and nothing said so until a restore
came up short: private keys without their HSM link, users without their MFA
secret, SMTP without its OAuth2 credentials.

Each section below names the model it comes from, the fields that identify a
row across two installations (never the primary key, which means nothing on
the target), the columns deliberately left out with the reason, and the
columns holding secrets that must be decrypted at export time so the archive
is readable on an installation with a different database key.

`tests/test_backup_manifest.py` compares this file to the models themselves:
a new table or a new column fails the suite until it is either exported or
excluded here, on purpose and in writing.
"""
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class Section:
    """One section of the archive."""

    model: str                      # "module:ClassName"
    identity: Tuple[str, ...]       # columns identifying a row across installs
    exclude: Dict[str, str] = field(default_factory=dict)   # column -> reason
    secrets: Tuple[str, ...] = ()   # columns decrypted at export
    references: Dict[str, str] = field(default_factory=dict)
    """Columns carrying the number another section's row happens to have on
    this installation, mapped to that section: the export writes the identity
    of the row beside the number, and the restore resolves that identity
    against the target, whose numbering is its own.

    A column that already says the same thing on every installation is not a
    reference and must not be declared as one. Two were: the `used_by_account_id`
    of an EAB credential and the `account_id` of an ACME client order both hold
    the ACME account id, the string the protocol itself uses, while the section
    they named is indexed by primary key. Nothing ever matched, so no identity
    was written beside them; the restore found none, and cleared a link that
    would have survived untouched had nothing been declared at all."""
    stored: Dict[str, str] = field(default_factory=dict)
    """How a secret that is a plain column is kept in that column, for the
    secrets whose name is not a property of the model.

    `secrets` says a column must leave the installation in the clear, so the
    archive is readable on a server with another key. It did not say what to
    do on the way back, and the restore assigned the archive's cleartext
    straight to the column: an ACME account key, a deployment SSH key, a SCEP
    challenge, an Intune client secret and a webhook signing secret landed in
    the database readable, on an installation that had them encrypted before
    the restore. Where the name is a property the setter re-encrypts and
    there is nothing to declare; where it is a plain column, the layer the
    application writes it with is named here:

    * `master` for `security.encryption.encrypt_text`, the key-encryption key;
    * `database` for `utils.encryption.encrypt_if_needed`, the database key;
    * `fields` for a JSON object whose sensitive values are each under the database key.

    A plain column absent from this mapping is one the application reads
    directly, in the clear: the Argon2 hashes of the backup codes.
    Encrypting those would hand the application a ciphertext it never
    decrypts. `tests/test_backup_manifest.py` refuses a secret that is
    neither a property, nor named here, nor named there as read in the
    clear."""
    optional: bool = False          # historical, exported only when asked
    custom: bool = False            # a dedicated exporter adds to this section
    handled: Dict[str, str] = field(default_factory=dict)
    """Columns the dedicated exporter writes under another name, e.g. the
    DER blob `crt` written as the PEM `certificate_pem`. Decided about, like
    an exclusion, but carried rather than dropped."""


# Columns every table has and no archive needs to carry as such.
_SURROGATE = {'id': 'primary key, meaningless on another installation'}

SECTIONS: Dict[str, Section] = {
    'users': Section(
        model='models:User',
        identity=('username',),
        exclude={
            **_SURROGATE,
            'failed_logins': 'live lockout counter, not part of the account',
            'locked_until': 'live lockout state',
            'login_count': 'usage statistic',
            'last_login': 'usage statistic',
            'password_reset_token': 'short-lived, and a restore must not carry a usable reset',
            'password_reset_expires': 'goes with the reset token',
            'totp_last_step': 'live replay guard of the TOTP codes',
            'session_version': 'live session state: an older value would reopen sessions closed since the backup',
            'has_sso_identity': 'derived from user_sso_identities, set again once the restore wrote them',
        },
        secrets=('totp_secret', 'backup_codes'),
        references={'custom_role_id': 'custom_roles'},
    ),
    'certificate_authorities': Section(
        model='models:CA',
        identity=('refid',),
        # The id is carried: a replacement may write it back (restore/object_ids.py)
        exclude={'crl_failure': 'runtime state: why this instance could not sign its last CRL',
                 'crl_failed_at': 'runtime state, with crl_failure'},
        references={'hsm_key_id': 'hsm_keys', 'owner_group_id': 'groups'},
        custom=True,
        handled={'crt': 'certificate_pem', 'prv': 'private_key_pem_encrypted',
                 'csr': 'csr_pem'},
    ),
    'certificates': Section(
        model='models:Certificate',
        identity=('refid',),
        # The id is carried: a replacement may write it back (restore/object_ids.py)
        exclude={'key_bits': 'derived from crt on restore, by the listener on Certificate.crt',
                 'sig_hash': 'derived from crt on restore, by the listener on Certificate.crt',
                 'subject_key': 'derived from crt on restore, by the listener on Certificate.crt',
                 'validation_type': 'derived from crt on restore, by the listener on Certificate.crt',
                 'no_rev_avail': 'derived from crt on restore, by the listener on Certificate.crt'},
        references={'template_id': 'certificate_templates', 'owner_group_id': 'groups',
                    'related_certificate_id': 'certificates',
                    'version_of_id': 'certificates',
                    'windows_profile_id': 'windows_enrollment_profiles'},
        custom=True,
        handled={'crt': 'certificate_pem', 'prv': 'private_key_pem_encrypted',
                 'csr': 'csr_pem'},
    ),
    'revoked_serials': Section(
        model='models.revoked_serial:RevokedSerial',
        identity=('caref', 'serial_number'),
        exclude={**_SURROGATE, 'created_at': 'bookkeeping, revoked_at is the fact'},
        references={'certificate_id': 'certificates'},
        custom=True,
    ),
    'compromised_keys': Section(
        model='models.compromised_key:CompromisedKeyRecord',
        identity=('public_key_sha256',),
        exclude={**_SURROGATE},
    ),
    # Keys UCM generated: a CA in CA/Browser Forum mode keeps refusing them (BR 6.1.1.3)
    'generated_keys': Section(
        model='models.generated_key:GeneratedKeyRecord',
        identity=('public_key_sha256',),
        exclude={**_SURROGATE},
    ),
    # The CRL number reached by each issuer: a restore continues from it
    'crl_number_counters': Section(
        model='models.crl:CRLNumberCounter',
        identity=('issuer_key',),
        exclude={**_SURROGATE, 'updated_at': 'bookkeeping, last_number is the fact'},
    ),
    # The uploaded CRL each CA serves (export_generic._ROWS): its key is elsewhere, UCM cannot sign it again
    'uploaded_crls': Section(
        model='models.crl:CRLMetadata',
        identity=('ca_id', 'crl_number'),
        exclude={**_SURROGATE,
                 'created_at': 'bookkeeping, this_update is the fact',
                 'updated_at': 'bookkeeping, this_update is the fact',
                 'this_update': 'read from the CRL', 'next_update': 'read from the CRL',
                 'revoked_count': 'read from the CRL',
                 'is_delta': 'an uploaded CRL is a complete one', 'base_crl_number': 'an uploaded CRL is a complete one',
                 'is_external': 'only uploaded CRLs are carried',
                 'entries_recorded': 'state of the register here: the target reads the entries again'},
        references={'ca_id': 'certificate_authorities'},
        custom=True,
        handled={'crl_der': 'crl_pem'},
    ),
    # The final revocations of a deleted CA, for the CA of its name and key that comes back
    'kept_revocations': Section(
        model='models.kept_revocation:KeptRevocation',
        identity=('issuer_key', 'serial_number'),
        exclude={**_SURROGATE, 'created_at': 'bookkeeping, the revocation is the fact'},
    ),
    'groups': Section(
        model='models.group:Group',
        identity=('name',),
        exclude={**_SURROGATE},
    ),
    'custom_roles': Section(
        model='models.rbac:CustomRole',
        identity=('name',),
        exclude={**_SURROGATE},
        # A role built on another one. The number is the source's, so the
        # restored role inherited from whichever role happened to hold it.
        references={'inherits_from': 'custom_roles'},
    ),
    # The CAs a limited permission covers; the CA number follows its refid (#464)
    'custom_role_ca_scopes': Section(
        model='models.ca_scope:CustomRoleCAScope',
        identity=('role_id', 'ca_id'),
        exclude={**_SURROGATE},
        references={'role_id': 'custom_roles', 'ca_id': 'certificate_authorities'},
    ),
    'group_ca_scopes': Section(
        model='models.ca_scope:GroupCAScope',
        identity=('group_id', 'ca_id'),
        exclude={**_SURROGATE},
        references={'group_id': 'groups', 'ca_id': 'certificate_authorities'},
    ),
    'role_permissions': Section(
        model='models.rbac:RolePermission',
        identity=('role_id', 'permission'),
        exclude={**_SURROGATE},
        references={'role_id': 'custom_roles'},
    ),
    'certificate_templates': Section(
        model='models.certificate_template:CertificateTemplate',
        identity=('name',),
        exclude={**_SURROGATE},
    ),
    'ca_template_pins': Section(
        model='models.ca_template_pin:CATemplatePin',
        identity=('ca_id', 'template_id'),
        exclude={**_SURROGATE},
        references={'ca_id': 'certificate_authorities', 'template_id': 'certificate_templates'},
    ),
    'ca_cross_certificates': Section(
        model='models.ca_cross_certificate:CACrossCertificate',
        identity=('fingerprint_sha256',),
        exclude={**_SURROGATE},
        references={'ca_id': 'certificate_authorities'},
    ),
    'ca_previous_certificates': Section(
        model='models.ca_previous_certificate:CAPreviousCertificate',
        identity=('fingerprint_sha256',),
        exclude={**_SURROGATE},
        references={'ca_id': 'certificate_authorities'},
    ),
    'trusted_certificates': Section(
        model='models.truststore:TrustedCertificate',
        identity=('fingerprint_sha256',),
        exclude={**_SURROGATE},
    ),
    'sso_providers': Section(
        model='models.sso:SSOProvider',
        identity=('name',),
        exclude={**_SURROGATE, 'last_used_at': 'usage statistic'},
        secrets=('oauth2_client_secret', 'ldap_bind_password'),
    ),
    'hsm_providers': Section(
        model='models.hsm:HsmProvider',
        identity=('name',),
        exclude={
            **_SURROGATE,
            'status': 'live connection state, retested on the target',
            'last_tested_at': 'live connection state',
            'error_message': 'live connection state',
            'failure_cause': 'live connection state: a provider suspended on the target stays so',
            'failing_since': 'live connection state',
            'accepted_config': 'live connection state: what this module took from this installation',
        },
        secrets=('config',),
        stored={'config': 'fields'},
        references={'created_by': 'users'},
    ),
    'hsm_keys': Section(
        model='models.hsm:HsmKey',
        identity=('provider_id', 'key_identifier'),
        exclude={**_SURROGATE},
        references={'provider_id': 'hsm_providers'},
    ),
    'api_keys': Section(
        model='models.api_key:APIKey',
        # The hash, not the prefix: the prefix is nullable and rows predating
        # it carry none, so it cannot identify a key on another installation.
        identity=('key_hash',),
        exclude={**_SURROGATE, 'last_used_at': 'usage statistic'},
        references={'user_id': 'users'},
    ),
    'auth_certificates': Section(
        model='models.auth_certificate:AuthCertificate',
        # Unique since migration 130; the restorer looks for the fingerprint first
        identity=('cert_issuer', 'cert_serial'),
        exclude={**_SURROGATE, 'last_used_at': 'usage statistic'},
        references={'user_id': 'users'},
    ),
    'smtp_config': Section(
        model='models.email_notification:SMTPConfig',
        identity=('id',),
        exclude={},
        secrets=('smtp_password', 'smtp_oauth_client_secret', 'smtp_oauth_refresh_token'),
    ),
    'notification_config': Section(
        model='models.email_notification:NotificationConfig',
        # One row per kind of notification, seven of them on any
        # installation, told apart by a `type` the table declares unique.
        # Identified by the primary key it read as a section holding a single
        # row, which it is not: a restore through the generic path would have
        # applied all seven onto the same one, and the six others would have
        # kept whatever the target held.
        identity=('type',),
        exclude={**_SURROGATE},
    ),
    'certificate_policies': Section(
        model='models.policy:CertificatePolicy',
        identity=('name',),
        exclude={**_SURROGATE},
        references={'ca_id': 'certificate_authorities',
                    'template_id': 'certificate_templates',
                    'approval_group_id': 'groups'},
    ),
    'approval_requests': Section(
        model='models.policy:ApprovalRequest',
        identity=('certificate_id', 'created_at'),
        exclude={**_SURROGATE},
        references={'certificate_id': 'certificates', 'policy_id': 'certificate_policies',
                    'requester_id': 'users', 'ca_id': 'certificate_authorities'},
    ),
    'dns_providers': Section(
        model='models.acme_models:DnsProvider',
        identity=('name',),
        exclude={**_SURROGATE},
        secrets=('credentials',),
    ),
    'acme_accounts': Section(
        model='models.acme_models:AcmeAccount',
        identity=('account_id',),
        exclude={**_SURROGATE},
    ),
    'acme_eab_credentials': Section(
        model='models.acme_models:AcmeEabCredential',
        identity=('kid',),
        exclude={**_SURROGATE},
        secrets=('hmac_key_b64',),
        # `used_by_account_id` holds the ACME account id itself, as text, and
        # is deliberately not a reference: see the note above `references`.
        references={'created_by_user_id': 'users', 'revoked_by_user_id': 'users'},
    ),
    'acme_devices': Section(
        model='models.acme_device:AcmeDevice',
        identity=('identifier',),
        exclude={**_SURROGATE},
    ),
    'acme_domains': Section(
        model='models.acme_models:AcmeDomain',
        identity=('domain',),
        exclude={**_SURROGATE},
        references={'dns_provider_id': 'dns_providers', 'issuing_ca_id': 'certificate_authorities'},
    ),
    'acme_local_domains': Section(
        model='models.acme_models:AcmeLocalDomain',
        identity=('domain',),
        exclude={**_SURROGATE},
        # The authority that signs for this zone, and a column that cannot be
        # empty. Written with the source's number it named another authority
        # here, so the zone was signed by whoever held that number, and
        # PostgreSQL refused the row outright.
        references={'issuing_ca_id': 'certificate_authorities'},
    ),
    'acme_client_accounts': Section(
        model='models.acme_client_account:AcmeClientAccount',
        # Several accounts may share a directory URL and a mailbox (#276):
        # the label tells them apart, unique since migration 124. Before the
        # plan, restore/names.py matches an archived account by
        # (directory_url, account_url) and renames it when its label clashes.
        identity=('label',),
        # A key change under way travels: the CA may hold either key
        exclude={**_SURROGATE, 'key_change_at': 'when the source last asked for a key change, meaningless elsewhere',
                 'key_change_refused_at': 'when the CA refused it to the source: asked again after a restore'},
        secrets=('account_key', 'next_account_key', 'eab_hmac_key'),
        # eab_hmac_key is a property that writes under the KEK itself: no layer to name
        stored={'account_key': 'master', 'next_account_key': 'master'},
    ),
    'acme_client_orders': Section(
        model='models.acme_models:AcmeClientOrder',
        # What never changes on an order: a renewal hands the parent its
        # child's `order_url`, and two rows left by the renewal doubling share one.
        identity=('environment', 'domains', 'created_at'),
        exclude={
            **_SURROGATE,
            'renewal_claimed_at': 'lease of a renewal running on the source, meaningless elsewhere',
        },
        # Property `pending_key`: exported as a PEM, the setter re-encrypts it on restore.
        secrets=('pending_key',),
        # `account_id` names the local ACME account by its account id, the
        # string the protocol itself uses, and is deliberately not a
        # reference: see the note above `references`.
        references={'dns_provider_id': 'dns_providers',
                    'acme_client_account_id': 'acme_client_accounts',
                    'certificate_id': 'certificates',
                    'source_certificate_id': 'certificates',
                    'renewal_of_order_id': 'acme_client_orders'},
    ),
    'acme_dns_update_keys': Section(
        model='models.acme_dns_update:AcmeDnsUpdateKey',
        identity=('name',),
        exclude={**_SURROGATE, 'last_used_at': 'usage statistic'},
        # Property `secret`: the setter re-encrypts on restore.
        secrets=('secret',),
        references={'acme_client_account_id': 'acme_client_accounts',
                    'eab_credential_id': 'acme_eab_credentials',
                    'created_by_user_id': 'users'},
    ),
    'ssh_cas': Section(
        model='models.ssh:SSHCertificateAuthority',
        identity=('refid',),
        exclude={**_SURROGATE},
        references={'owner_group_id': 'groups', 'hsm_key_id': 'hsm_keys'},
        custom=True,
        handled={'private_key': 'private_key_pem_encrypted'},
    ),
    'ssh_certificates': Section(
        model='models.ssh:SSHCertificate',
        identity=('serial', 'ssh_ca_id'),
        exclude={**_SURROGATE},
        references={'ssh_ca_id': 'ssh_cas',
                    'owner_group_id': 'groups'},
    ),
    'ssh_hosts': Section(
        model='models.ssh:SSHHost',
        identity=('refid',),
        exclude={**_SURROGATE, 'token_id': 'the enrollment token, never in an archive',
                 'challenge': 'a pending renewal challenge, valid for minutes',
                 'challenge_expires_at': 'a pending renewal challenge, valid for minutes'},
        references={'ssh_ca_id': 'ssh_cas', 'certificate_id': 'ssh_certificates'},
    ),
    # The KRL lines of deleted certificates without expiry (#497): a restore without them unrevokes
    'ssh_revocation_tombstones': Section(
        model='models.ssh:SSHRevocationTombstone',
        identity=('refid',),
        exclude={**_SURROGATE},
        references={'ssh_ca_id': 'ssh_cas'},
    ),
    'microsoft_cas': Section(
        model='models.msca:MicrosoftCA',
        identity=('name',),
        exclude={
            **_SURROGATE,
            'last_test_at': 'live connection state',
            'last_test_result': 'live connection state',
            'last_crl_sync_at': 'live sync state',
            'last_crl_sync_result': 'live sync state',
            'last_inventory_sync_at': 'live sync state',
            'last_inventory_sync_result': 'live sync state',
            'last_synced_request_id': 'live sync state',
        },
        # `client_key_pem` is the private key of the certificate UCM presents
        # to the authority: a mTLS connection's own key, kept encrypted at
        # rest like the two passwords beside it. Left undeclared, the archive
        # carried the ciphertext the source stored and the target came back
        # with a key it cannot open, so the connection it was there to make
        # could never be made again.
        secrets=('password', 'winrm_password', 'client_key_pem'),
    ),
    'msca_requests': Section(
        model='models.msca:MSCARequest',
        identity=('msca_id', 'request_id'),
        exclude={**_SURROGATE},
        references={'msca_id': 'microsoft_cas',
                    'cert_id': 'certificates',
                    'csr_id': 'certificates'},
        optional=True,
    ),
    'intune_apps': Section(
        model='models.scep:IntuneApp',
        identity=('name',),
        exclude={
            **_SURROGATE,
            'last_test_at': 'live connection state',
            'last_test_result': 'live connection state',
        },
        secrets=('client_secret',),
        stored={'client_secret': 'database'},
    ),
    'scep_profiles': Section(
        model='models.scep:ScepProfile',
        identity=('name',),
        exclude={
            **_SURROGATE,
            'intune_tenant_id': 'frozen by 092, the app registration lives in intune_apps',
            'intune_client_id': 'frozen by 092, the app registration lives in intune_apps',
            'intune_client_secret': 'frozen by 092, the app registration lives in intune_apps',
            'intune_last_test_at': 'frozen by 092, live connection state of the app',
            'intune_last_test_result': 'frozen by 092, live connection state of the app',
        },
        secrets=('challenge_password',),
        stored={'challenge_password': 'master'},
        references={'template_id': 'certificate_templates',
                    'intune_app_id': 'intune_apps'},
    ),
    'scep_ra_certs': Section(
        model='models.scep_ra_cert:ScepRaCert',
        # Carried, unlike the EST key generator pointer: a restore keeps the RA its clients
        # encrypt to, the previous one included, so the requests pending under them complete
        identity=('profile_id', 'role'),
        exclude={**_SURROGATE},
        references={'profile_id': 'scep_profiles', 'certificate_id': 'certificates'},
    ),
    # The code signing profiles (#537), the API key each one accepts and the journal of what was signed
    'code_signing_profiles': Section(
        model='models.code_signing:CodeSigningProfile',
        identity=('refid',),
        exclude={**_SURROGATE},
    ),
    'code_signing_profile_keys': Section(
        model='models.code_signing:CodeSigningProfileKey',
        identity=('key_hash',),
        exclude={**_SURROGATE},
        references={'profile_id': 'code_signing_profiles'},
    ),
    'code_signatures': Section(
        model='models.code_signing:CodeSignature',
        identity=('refid',),
        exclude={**_SURROGATE},
        references={'profile_id': 'code_signing_profiles'},
    ),
    'ad_connector': Section(
        model='models.ad_connector:ADConnectorConfig',
        identity=('name',),
        exclude={
            **_SURROGATE,
            'last_test_at': 'live connection state',
            'last_test_result': 'live connection state',
            'health': 'live connection state: this installation\'s view of '
                      'which domain controllers answered, meaningless on another',
        },
        secrets=('bind_password',),
    ),
    'windows_enrollment_profiles': Section(
        model='models.windows_profile:WindowsEnrollmentProfile',
        identity=('name',),
        exclude={**_SURROGATE},
        # The keytab travels like the connector's bind password, re-encrypted on restore
        secrets=('keytab',),
        stored={'keytab': 'master'},
        references={'connector_id': 'ad_connector'},
    ),
    'windows_profile_templates': Section(
        model='models.windows_profile:WindowsProfileTemplate',
        identity=('profile_id', 'template_id'),
        exclude={**_SURROGATE},
        references={'profile_id': 'windows_enrollment_profiles',
                    'template_id': 'certificate_templates'},
    ),
    'webhook_endpoints': Section(
        model='services.webhook_service:WebhookEndpoint',
        identity=('name',),
        exclude={
            **_SURROGATE,
            'last_success': 'delivery statistic',
            'last_failure': 'delivery statistic',
            'failure_count': 'delivery statistic',
            '_auth_token': "under this installation's key; the token travels in the clear as auth_token",
        },
        secrets=('secret', 'auth_token'),
        stored={'secret': 'database'},
    ),
    'deploy_targets': Section(
        model='models.deploy:DeployTarget',
        identity=('name',),
        exclude={
            **_SURROGATE,
            'last_success_at': 'delivery statistic',
            'last_failure_at': 'delivery statistic',
            'failure_count': 'delivery statistic',
        },
        secrets=('private_key', 'http_headers'),
        stored={'private_key': 'master', 'http_headers': 'master'},
    ),
    'deploy_bindings': Section(
        model='models.deploy:DeployBinding',
        identity=('target_id', 'certificate_id'),
        exclude={**_SURROGATE},
        references={'target_id': 'deploy_targets', 'certificate_id': 'certificates',
                    'attention_successor_id': 'certificates'},
    ),
    'crl_deploy_bindings': Section(
        model='models.deploy:CRLDeployBinding',
        identity=('target_id', 'ca_id'),
        exclude={**_SURROGATE},
        references={
            'target_id': 'deploy_targets',
            'ca_id': 'certificate_authorities',
        },
    ),
    'scan_profiles': Section(
        model='models.discovered_certificate:ScanProfile',
        identity=('name',),
        exclude={**_SURROGATE},
    ),
    'scan_runs': Section(
        model='models.discovered_certificate:ScanRun',
        identity=('scan_profile_id', 'started_at'),
        exclude={**_SURROGATE},
        references={'scan_profile_id': 'scan_profiles'},
        optional=True,
    ),
    'discovered_certificates': Section(
        model='models.discovered_certificate:DiscoveredCertificate',
        # The endpoint, as the table's unique constraint has it: its certificate changes
        identity=('target', 'port', 'sni_hostname'),
        exclude={**_SURROGATE},
        references={'scan_profile_id': 'scan_profiles',
                    'ucm_certificate_id': 'certificates'},
        optional=True,
    ),
    'scep_requests': Section(
        model='models.scep:SCEPRequest',
        # Unique per CA only (RFC 8894 §3.2.1.1), as the table's constraint says
        identity=('transaction_id', 'ca_refid'),
        exclude={**_SURROGATE},
        references={'profile_id': 'scep_profiles'},
        optional=True,
    ),
    'key_recovery_requests': Section(
        model='models.key_recovery:KeyRecoveryRequest',
        identity=('cert_refid', 'requested_at'),
        exclude={**_SURROGATE},
        # `cert_id` is no reference: the restorer points it at the certificate
        # of `cert_refid` here, and cancels an open request whose certificate is not.
        references={'requested_by_id': 'users', 'decided_by_id': 'users'},
    ),
    'audit_logs': Section(
        model='models.audit_log:AuditLog',
        identity=('entry_hash',),
        # The id is carried: the entry's seal covers it (restore/audit_ids.py)
        exclude={},
        optional=True,
    ),
    'configuration': Section(
        model='models:SystemConfig',
        identity=('key',),
        exclude={**_SURROGATE},
        custom=True,
    ),
    'group_members': Section(
        model='models.group:GroupMember',
        identity=('group_id', 'user_id'),
        exclude={**_SURROGATE},
        references={'group_id': 'groups', 'user_id': 'users'},
    ),
    # The providers that open each account; one whose provider the restore cannot place is
    # left as an orphan of an unknown IdP, which no sign-in takes back by itself.
    'user_sso_identities': Section(
        model='models.user:UserSSOIdentity',
        identity=('user_id', 'provider_id', 'orphan_of'),
        exclude={**_SURROGATE},
        references={'user_id': 'users', 'provider_id': 'sso_providers'},
    ),
    'webauthn_credentials': Section(
        model='models.webauthn:WebAuthnCredential',
        identity=('credential_id',),
        exclude={**_SURROGATE, 'last_used_at': 'usage statistic'},
        references={'user_id': 'users'},
    ),
}


# Tables no archive carries, each with the reason it is not a loss.
EXCLUDED_TABLES: Dict[str, str] = {
    'acme_nonces': 'single-use protocol nonces, valid for minutes',
    'acme_orders': 'in-flight protocol state; a client retries against the restored server',
    'acme_authorizations': 'in-flight protocol state, tied to orders',
    'acme_eab_issuances': ('what the EAB quotas count over their windows: runtime state, '
                           'a restore starts each window again'),
    'acme_challenges': 'in-flight protocol state, tied to authorizations',
    'acme_proxy_dns_challenges': ('expected TXT values of in-flight proxy orders, valid for at most 24 hours; '
                                  'rebuilt when the client fetches the authorization'),
    'acme_proxy_challenge_links': ('which in-flight proxy order a challenge belongs to, kept 24 hours; '
                                   'rebuilt when the client fetches the authorization'),
    'crls': 'regenerated from the CAs and their revocation records',
    'ssh_krls': 'the published KRL of each SSH CA, rebuilt from its revoked certificates',
    'ssh_host_enrollment_tokens': 'single-use tokens valid for hours at most; a new one is created for a host',
    'ocsp_responses': 'a response cache, rebuilt on demand',
    'est_signer_certs': 'which certificate signs EST key packages; a new one is issued on first use',
    'notification_log': 'delivery history, not configuration',
    'auto_renewal_failures': 'what the last auto-renewal pass could not renew: the next pass writes it again',
    'webhook_deliveries': 'delivery queue and history; endpoints are exported',
    'deploy_deliveries': 'delivery queue and history; targets and bindings are exported',
    'user_sessions': 'live sessions, deliberately not carried into a restore',
    'pro_sso_sessions': 'live SSO sessions',
    'flask_sessions': 'the SQL session store (PostgreSQL without Redis): live sessions, emptied after every restore',
    'pro_sso_saml_message_ids': 'pending SAML request ids and a replay cache, valid for minutes',
    'pro_sso_sign_in_tests': 'OIDC and SAML sign-in tests: reports valid for minutes, emptied rows kept a day',
    'webauthn_challenges': 'single-use registration and login challenges',
    'related_cert_requests': 'a replay cache of relatedCertRequests, each honoured for at most 7 days',
    'cluster_nodes': 'heartbeats of the running HA nodes: runtime state of one cluster, never restored',
    'scheduler_requests': 'pending run-now requests of one cluster: runtime state, never restored',
    'cluster_commands': 'HA reload and restart queue of one cluster: runtime state, never restored',
    'cluster_maintenance': 'the HA maintenance a restore holds while it runs: runtime state, never restored',
    'encryption_keys': ('data-encryption keys wrapped by this installation\'s key-encryption key: '
                        'the archive carries the values in the clear and the target encrypts them '
                        'under its own key'),
    'websocket_relay': 'WebSocket events waiting minutes for the web workers: runtime state, never restored',
    'shared_files': ('the Kerberos keytab file every node writes, rebuilt from the profiles '
                     'when their section is restored and at startup, and the HTTPS pair, '
                     'carried as the https_server files instead'),
    'backup_archives': 'the HA archive store: earlier archives, never carried inside a new one',
    'backup_archive_chunks': 'the bytes of the HA archive store, never carried inside a new archive',
    'discovery_host_results': ('what the last scans made of each host: another scan writes it again; '
                               'the count of each outcome travels with its scan_runs row'),
    'file_removals': 'paths a restore removed, deleted by each node from its own disk: never restored',
    'background_jobs': ('backups, restores and audit verifications in progress or done: runtime state '
                        'of this installation, kept across a restore, never exported'),
    'second_factor_failures': 'second-factor and WebAuthn lockout counters: runtime state, never restored',
    'schema_migrations': 'migration bookkeeping of the target, never of the source',
    'alembic_version': 'migration bookkeeping of the target',
}


@dataclass(frozen=True)
class SettingReference:
    """A setting that names a row by its number, in its key, its value, or both."""

    pattern: str                    # regular expression matching the whole key
    value: Optional[str] = None     # section the value names (a number, or a refid)
    key: Optional[str] = None       # section the number in the key (group 1) names


# Settings holding a row number: carried with the identity of that row
# (`settings_refs` in the configuration section) and renumbered on restore.
# A refid reads the same everywhere and is not one of them: acme.device.issuing_ca_refid, est_ca_refid,
# tsa_ca_refid, tsa_signer_cert_refid, mtls_trusted_ca_id, https_bound_certificate_refid, https_binding_left_behind_for,
# est_labels. The number in `ca_url_alias_<n>` is the one published URLs carry,
# and stays the source's.
SETTING_REFERENCES: Tuple[SettingReference, ...] = (
    SettingReference(r'scep_ca_id', value='certificate_authorities'),
    SettingReference(r'acme\.issuing_ca_id', value='certificate_authorities'),
    SettingReference(r'acme_public_tls_cert_id', value='certificates'),
    SettingReference(r'acme\.proxy\.acme_account_id', value='acme_client_accounts'),
    SettingReference(r'ocsp_responder_cert_(\d+)', key='certificate_authorities',
                     value='certificates'),
    SettingReference(r'scep_challenge_(\d+)(?:_generated_at)?', key='certificate_authorities'),
    SettingReference(r'cert_scts_(\d+)', key='certificates'),
    SettingReference(r'ca_url_cross_.+', value='ca_cross_certificates'),
)

# Settings naming a CA by refid: carried as they are by a backup (a refid reads the
# same everywhere), but a CA they name is not deleted (services/deletion_blockers.py).
CA_REFID_SETTINGS: Tuple[SettingReference, ...] = (
    SettingReference(r'acme\.device\.issuing_ca_refid', value='certificate_authorities'),
    SettingReference(r'est_ca_refid', value='certificate_authorities'),
    SettingReference(r'tsa_ca_refid', value='certificate_authorities'),
    SettingReference(r'mtls_trusted_ca_id', value='certificate_authorities'),
)
