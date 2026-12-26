/** What new certificates of an authority carry to find its CRL, its OCSP, its certificate and its policy. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Facts, Section } from '../../components/atelier'
import { copyRow } from '../../components/atelier/facts'
import { useNotification } from '../../contexts'
import { casService } from '../../services'
import { CheckLine, Field, UrlList } from '../protocols/atelierParts'
import { withKey } from './crlRows'

const URL_FIELDS = { cdp: 'cdp_urls', ocsp: 'ocsp_urls', aia: 'aia_ca_issuers_urls' }
const ANY_POLICY = '2.5.29.32.0'
const FAILED = 'messages.errors.saveFailed.generic'

export default function DistributionTab({ ca, act, write }) {
  const { t } = useTranslation()
  const { showConfirm } = useNotification()
  const [saving, setSaving] = useState(false)
  // The list a URL is being added to, and the policy as typed: saved on leaving the field
  const [adding, setAdding] = useState({ type: null, value: '' })
  const [cps, setCps] = useState({ uri: ca.cps_uri || '', oid: ca.cps_oid || ANY_POLICY })
  const set = async (patch, done = 'common.saved') => {
    setSaving(true)
    const saved = await act(() => casService.update(ca.id, patch), { done, failed: FAILED, patch: true })
    setSaving(false)
    return saved
  }
  const toggleAia = () => act(() => casService.update(ca.id, { aia_ca_issuers_enabled: !ca.aia_ca_issuers_enabled }), {
    done: [ca.aia_ca_issuers_enabled ? 'crlOcsp.aiaIssuersDisabled' : 'crlOcsp.aiaIssuersEnabled', { name: ca.descr }], failed: 'crlOcsp.toggleAiaFailed', patch: true,
  })
  const enableNames = async () => {
    const confirmed = await showConfirm(t('crlOcsp.namedUrlsConfirm', { name: ca.descr }), { title: t('crlOcsp.namedUrlsTitle'), confirmText: t('crlOcsp.namedUrlsEnable') })
    if (confirmed) set({ namedUrls: true }, (now) => ['crlOcsp.namedUrlsEnabled', { slug: now.url_slug }])
  }
  const close = () => setAdding({ type: null, value: '' })
  const list = (type, { label, enabled, placeholder, empty }) => {
    const urls = ca[URL_FIELDS[type]] || []
    const save = async (next) => { if (await set({ [URL_FIELDS[type]]: next })) close() }
    return (
      <UrlList urls={urls} label={label} busy={saving} empty={empty} placeholder={placeholder}
        onRemove={write ? (i) => save(urls.filter((_, n) => n !== i)) : undefined}
        adding={adding.type === type ? adding.value : null} onAdding={(v) => (v === null ? close() : setAdding({ type, value: v }))}
        onAdd={write && enabled ? () => adding.value.trim() && save([...urls, adding.value.trim()]) : undefined} />
    )
  }
  const section = (type, { title, ...rest }) => (
    <Section title={title}>{list(type, { label: title, empty: t(rest.enabled ? 'crlOcsp.urlNotConfigured' : 'common.disabled'), ...rest })}</Section>
  )

  return (
    <div className="module-detail">
      <Section title={t('crlOcsp.namedUrlsTitle')}>
        {ca.url_slug ? <Facts items={[copyRow(t('crlOcsp.slug'), ca.url_slug)]} /> : <p className="muted small">{t('crlOcsp.namedUrlsOff')}</p>}
        {!ca.url_slug && write && (
          <div className="copy-url"><Btn id="crl-named-urls" write disabled={saving || undefined} onClick={enableNames}>{t('crlOcsp.namedUrlsEnable')}</Btn></div>
        )}
      </Section>
      {section('cdp', { title: t('crlOcsp.cdp'), enabled: ca.cdp_enabled, placeholder: 'http://cdp.example.com/crl.pem' })}
      {section('ocsp', { title: 'OCSP', enabled: ca.ocsp_enabled, placeholder: 'http://ocsp.example.com/' })}
      <Section title={t('crlOcsp.aiaIssuersConfig')}>
        <div>
          <CheckLine id="crl-aia" checked={ca.aia_ca_issuers_enabled} disabled={!withKey(ca) || !write} onChange={toggleAia}>
            {t('crlOcsp.aiaIssuers')}
          </CheckLine>
        </div>
        {list('aia', { label: t('crlOcsp.aiaIssuersUrl'), enabled: ca.aia_ca_issuers_enabled, placeholder: 'http://ca.example.com/ca.cer', empty: ca.aia_ca_issuers_enabled ? t('crlOcsp.urlNotConfigured') : undefined })}
        <p className="muted small">{t('crlOcsp.includeURLsNote')}</p>
      </Section>
      <Section title={t('crlOcsp.cpsTitle')}>
        <CheckLine id="crl-cps" checked={ca.cps_enabled} disabled={saving || !write} onChange={(v) => set({ cps_enabled: v })}>
          {t('crlOcsp.cpsEnabled')}
        </CheckLine>
        <div className="form-fields">
          {ca.cps_enabled && (
            <>
              <Field label={t('crlOcsp.cpsUri')} id="crl-cps-uri" full>
                {(p) => (
                  <input {...p} type="url" className="mono" placeholder="http://ca.example.com/cps.pdf" value={cps.uri} disabled={!write || undefined}
                    onChange={(e) => setCps({ ...cps, uri: e.target.value })}
                    onBlur={(e) => { if (e.target.value !== (ca.cps_uri || '')) set({ cps_uri: e.target.value }) }} />
                )}
              </Field>
              <Field label={t('crlOcsp.cpsOid')} id="crl-cps-oid" full hint={t('crlOcsp.cpsOidNote')}>
                {(p) => (
                  <input {...p} className="mono" placeholder={ANY_POLICY} value={cps.oid} disabled={!write || undefined}
                    onChange={(e) => setCps({ ...cps, oid: e.target.value })}
                    onBlur={(e) => { if (e.target.value !== (ca.cps_oid || ANY_POLICY)) set({ cps_oid: e.target.value || ANY_POLICY }) }} />
                )}
              </Field>
            </>
          )}
        </div>
      </Section>
    </div>
  )
}
