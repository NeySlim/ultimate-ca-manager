import { useTranslation } from 'react-i18next'
import { Input, NumberInput, SecretInput, Select, ToggleSwitch, Notice } from '../../../components/atelier/Form'
import { shownNumber, typedNumber } from '../numberFields'

/**
 * One part of what UCM needs to read an LDAP directory, without a fold or a test: `part` is
 * `connection` (server, TLS, service account, base), `users` (the user search) or `groups`.
 */
export default function SsoLdapConnectionFields({ part, formData, handleChange, provider, secretProps }) {
  const { t } = useTranslation()
  const ad = formData._directoryType === 'ad'

  if (part === 'connection') {
    return (
      <>
        <Input id="sso-ldap-server" label={t('sso.ldapServer')} value={formData.ldap_server}
          onChange={e => handleChange('ldap_server', e.target.value)} placeholder={ad ? 'dc.example.com' : 'ldap.example.com'} />
        <NumberInput id="sso-ldap-port" label={t('common.portLabel')} value={shownNumber(formData.ldap_port)}
          onChange={e => handleChange('ldap_port', typedNumber(e))} />
        <ToggleSwitch checked={formData.ldap_use_ssl} label={t('sso.ldapUseSsl')}
          onChange={(val) => {
            handleChange('ldap_use_ssl', val)
            if (ad) handleChange('ldap_port', val ? 636 : 389)
          }} />
        {!formData.ldap_use_ssl && (
          <ToggleSwitch checked={formData.ldap_start_tls} onChange={(val) => handleChange('ldap_start_tls', val)}
            label={t('sso.ldapStartTls')} description={t('sso.ldapStartTlsHelp')} />
        )}
        {!formData.ldap_use_ssl && !formData.ldap_start_tls && <Notice tone="warn">{t('sso.ldapPlainWarning')}</Notice>}
        {(formData.ldap_use_ssl || formData.ldap_start_tls) && (
          <>
            <ToggleSwitch checked={formData.ldap_verify_ssl} onChange={(val) => handleChange('ldap_verify_ssl', val)} label={t('sso.verifySsl')} />
            {!formData.ldap_verify_ssl && <Notice tone="warn">{t('sso.sslWarning')}</Notice>}
          </>
        )}
        <Input id="sso-ldap-bind-dn" full label={t('sso.bindDn')} value={formData.ldap_bind_dn}
          onChange={e => handleChange('ldap_bind_dn', e.target.value)}
          placeholder={ad ? 'CN=svc-ldap,OU=Service Accounts,DC=example,DC=com' : t('sso.bindDnPlaceholder')} />
        <SecretInput id="sso-ldap-bind-password" label={t('sso.bindPassword')} value={formData.ldap_bind_password}
          onChange={e => handleChange('ldap_bind_password', e.target.value)} hasExistingValue={!!provider?.ldap_bind_password} {...secretProps} />
        <Input id="sso-ldap-base-dn" label={t('sso.baseDn')} value={formData.ldap_base_dn}
          onChange={e => handleChange('ldap_base_dn', e.target.value)} placeholder={ad ? 'DC=example,DC=com' : t('sso.baseDnPlaceholder')} />
      </>
    )
  }

  if (part === 'users') {
    return (
      <>
        <Input id="sso-ldap-user-filter" full label={t('sso.userFilter')} value={formData.ldap_user_filter}
          onChange={e => handleChange('ldap_user_filter', e.target.value)}
          placeholder={ad ? '(sAMAccountName={username})' : t('sso.userFilterPlaceholder')} />
        <Input id="sso-ldap-username-attr" label={t('sso.usernameAttr')} value={formData.ldap_username_attr}
          onChange={e => handleChange('ldap_username_attr', e.target.value)} placeholder={ad ? 'sAMAccountName' : 'uid'} />
        <Input id="sso-ldap-email-attr" label={t('sso.emailAttr')} value={formData.ldap_email_attr}
          onChange={e => handleChange('ldap_email_attr', e.target.value)} placeholder="mail" />
        <Input id="sso-ldap-fullname-attr" label={t('sso.fullnameAttr')} value={formData.ldap_fullname_attr}
          onChange={e => handleChange('ldap_fullname_attr', e.target.value)} placeholder={ad ? 'displayName' : 'cn'} />
        <Input id="sso-ldap-uid-attr" label={t('sso.uidAttr')} value={formData.ldap_uid_attr || ''}
          onChange={e => handleChange('ldap_uid_attr', e.target.value)} placeholder={ad ? 'objectGUID' : 'entryUUID'} hint={t('sso.uidAttrHelp')} />
        <Input id="sso-ldap-status-attr" label={t('sso.accountStatusAttr')} value={formData.account_status_attr || ''}
          onChange={e => handleChange('account_status_attr', e.target.value)} placeholder={ad ? 'userAccountControl' : 'accountStatus'} />
      </>
    )
  }

  return (
    <>
      <Input id="sso-ldap-group-filter" label={t('sso.groupFilter')} value={formData.ldap_group_filter}
        onChange={e => handleChange('ldap_group_filter', e.target.value)}
        placeholder={ad ? '(objectClass=group)' : t('sso.groupFilterPlaceholder')} />
      <Select id="sso-ldap-member-attr" label={t('sso.groupMemberAttr')} value={formData.ldap_group_member_attr || 'member'}
        onChange={value => handleChange('ldap_group_member_attr', value)}
        options={[
          { value: 'memberOf', label: t('sso.ldapGroupAttrs.memberOf') },
          { value: 'member', label: t('sso.ldapGroupAttrs.member') },
          { value: 'uniqueMember', label: t('sso.ldapGroupAttrs.uniqueMember') },
        ]} />
      <ToggleSwitch checked={formData.ldap_nested_groups === true} onChange={(val) => handleChange('ldap_nested_groups', val)}
        label={t('sso.ldapNestedGroups')} description={t('sso.ldapNestedGroupsHelp')} />
      {formData.ldap_nested_groups === true && <Notice tone="warn">{t('sso.ldapNestedGroupsWarning')}</Notice>}
      {/* With the nested option, the parent groups are searched under this base, memberOf included */}
      {((formData.ldap_group_member_attr || 'member') !== 'memberOf' || formData.ldap_nested_groups === true) && (
        <Input id="sso-ldap-group-base" label={t('sso.groupBaseDn')} value={formData.ldap_group_base_dn || ''}
          onChange={e => handleChange('ldap_group_base_dn', e.target.value)} placeholder="ou=groups,dc=example,dc=com"
          hint={t('sso.groupBaseDnHelp')} />
      )}
    </>
  )
}
