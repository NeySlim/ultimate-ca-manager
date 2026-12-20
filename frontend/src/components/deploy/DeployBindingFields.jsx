/**
 * The fields of a certificate's deployment on a target (#299): the three paths, the key path off
 * when UCM holds no key, the root and chain options, the reload command, then the sentence on paths.
 * An HTTP target (#428) takes no paths: its body template decides what is sent.
 * Shared by « Attacher une cible » and the deployment assistant.
 */
import { useTranslation } from 'react-i18next'
import { Icon } from '../atelier'
import { ChainVariantSelect } from '../ChainVariantSelect'

/**
 * `form` / `setForm`: the values; `httpTarget`, `allowPrivateKey`: the target's kind and whether its
 * template may send the key; `hasPrivateKey`: whether UCM holds the certificate's key; `before`: fields first in the grid.
 */
export function DeployBindingFields({ form, setForm, httpTarget = false, allowPrivateKey = false, hasPrivateKey = true, chainVariants = [], idPrefix = 'deploy', before }) {
  const { t } = useTranslation()
  const field = (key) => (e) => setForm({ ...form, [key]: e.target.value })
  const id = (name) => `${idPrefix}-${name}`
  const chainShown = httpTarget || Boolean(form.fullchain_path.trim())
  return (
    <>
      <div className="form-fields">
        {before}
        {httpTarget && (
          <p className="notice">
            <Icon name="help" />
            <span>
              {t('deploy.httpBindingHint', { chainVariable: '{{chain_pem}}', fullchainVariable: '{{fullchain_pem}}' })}
              {allowPrivateKey && ` ${t('deploy.httpBindingKeyHint')}`}
            </span>
          </p>
        )}
        {!httpTarget && (<>
          <div className="field full">
            <label htmlFor={id('cert-path')}>{t('deploy.certPath')}</label>
            <input id={id('cert-path')} className="mono" autoComplete="off" spellCheck={false} placeholder="/etc/ssl/certs/app.pem" value={form.cert_path} onChange={field('cert_path')} />
          </div>
          <div className="field full">
            <label htmlFor={id('key-path')}>{t('deploy.keyPath')}</label>
            <input id={id('key-path')} className="mono" autoComplete="off" spellCheck={false} placeholder="/etc/ssl/private/app.key" value={form.key_path} onChange={field('key_path')}
              disabled={!hasPrivateKey} aria-describedby={!hasPrivateKey ? `hint-${id('key-path')}` : undefined} />
            {!hasPrivateKey && <small id={`hint-${id('key-path')}`}>{t('deploy.noKeyInUcm')}</small>}
          </div>
          <div className="field full">
            <label htmlFor={id('fullchain-path')}>{t('deploy.fullchainPath')}</label>
            <input id={id('fullchain-path')} className="mono" autoComplete="off" spellCheck={false} placeholder="/etc/ssl/certs/app-fullchain.pem" value={form.fullchain_path} onChange={field('fullchain_path')} />
          </div>
        </>)}
        {chainShown && (
          <div className="field full">
            <label className="checkbox-line">
              <input type="checkbox" checked={form.include_root} aria-describedby={`hint-${id('root')}`}
                onChange={(e) => setForm({ ...form, include_root: e.target.checked })} />
              {t('export.includeRoot')}
            </label>
            <small id={`hint-${id('root')}`}>{t('export.includeRootDesc')}</small>
          </div>
        )}
        {chainShown && chainVariants.length > 1 && (
          <div className="field full">
            <label htmlFor={id('chain-variant')}>{t('chainVariant.label')}</label>
            <ChainVariantSelect id={id('chain-variant')} variants={chainVariants} disableUnservable
              value={form.chain_variant} onChange={(value) => setForm({ ...form, chain_variant: value })} />
            <small>{t('chainVariant.deployHint')}</small>
          </div>
        )}
        {!httpTarget && (
          <div className="field full">
            <label htmlFor={id('reload')}>{t('deploy.reloadCommand')}</label>
            <input id={id('reload')} className="mono" autoComplete="off" spellCheck={false} placeholder="/usr/sbin/nginx -t && /usr/sbin/nginx -s reload"
              value={form.reload_command} onChange={field('reload_command')} maxLength={512} aria-describedby={`hint-${id('reload')}`} />
            <small id={`hint-${id('reload')}`}>{t('deploy.reloadCommandHint')}</small>
          </div>
        )}
      </div>
      {!httpTarget && <p className="small muted" style={{ marginTop: 16 }}>{t('deploy.pathsHint')}</p>}
    </>
  )
}

export default DeployBindingFields
