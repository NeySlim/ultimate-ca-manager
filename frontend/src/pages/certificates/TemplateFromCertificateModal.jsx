/**
 * "Create template from certificate" (#474): the template editor seeded from a certificate, its own
 * state apart from any template being edited. Nothing is created before the operator saves.
 */
import { lazy, Suspense, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Modal } from '../../components/atelier/Form'
import { Icon } from '../../components/atelier/Icon'
import { SkeletonPanel } from '../../components/atelier'
import { WindowBoundary } from '../../components/detached/WindowBoundary'
import { importTwice } from '../../navigation/pages'
import { templatesService } from '../../services'
import { useNotification } from '../../contexts'
import { templateSeedFromCertificate } from '../../lib/duplicateCertificate'

// The editor lives with the Templates page: loaded when this dialog opens, not with the inspector
const TemplateForm = lazy(() => importTwice(() => import('../TemplatesPage')).then((m) => ({ default: m.TemplateForm })))

const SAN_LABEL = { dns: 'DNS', ip: 'IP', email: 'Email', uri: 'URI', upn: 'UPN' }

/**
 * @param {object} p
 * @param {object} p.certificate  the certificate as GET /certificates/<id> returns it
 * @param {() => void} p.onClose
 * @param {(created: object) => void} [p.onCreated]
 */
export function TemplateFromCertificateModal({ certificate, onClose, onCreated }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const [seeded, setSeeded] = useState(null)
  const name = certificate?.cn || certificate?.common_name || ''

  // Template names are unique: the proposed one avoids those already taken
  useEffect(() => {
    let cancelled = false
    Promise.resolve().then(() => templatesService.getAll())
      .then((res) => (res?.data || res || []).map((tpl) => tpl?.name).filter(Boolean), () => [])
      .then((takenNames) => { if (!cancelled) setSeeded(templateSeedFromCertificate(certificate, { takenNames, nameFor: (cn) => t('templates.fromCertificate.defaultName', { cn }), fallbackCn: t('templates.fromCertificate.defaultCn') })) })
    return () => { cancelled = true }
  }, [certificate]) // eslint-disable-line react-hooks/exhaustive-deps

  const create = async (data) => {
    try {
      const res = await templatesService.create(data)
      showSuccess(t('messages.success.create.template'))
      onCreated?.(res?.data || res)
      onClose()
    } catch (error) {
      showError(error?.message || t('messages.errors.createFailed.template'))
    }
  }

  const types = seeded?.sanTypes?.map((s) => SAN_LABEL[s]).join(', ')
  return (
    <Modal open onClose={onClose} title={t('templates.fromCertificate.title', { name })} size="xl" testId="template-from-cert-dialog">
      {!seeded ? <SkeletonPanel label={t('common.loading')} /> : (
        <>
          <div className="notice" role="note" data-testid="template-from-cert-note">
            <Icon name="help" />
            <span>
              {t('templates.fromCertificate.intro')}{' '}
              {types ? t('templates.fromCertificate.sanTypes', { name, types }) : t('templates.fromCertificate.sanTypesNone', { name })}
              {seeded.notes.length > 0 && (
                <>
                  {' '}{t('certificates.duplicate.notCopied')}
                  <ul className="duplicate-notes">{seeded.notes.map((n) => <li key={`${n.key}:${JSON.stringify(n.params || {})}`}>{t(n.key, n.params)}</li>)}</ul>
                </>
              )}
            </span>
          </div>
          <WindowBoundary>
            <Suspense fallback={<SkeletonPanel label={t('common.loading')} />}>
              <TemplateForm template={seeded.seed} onSubmit={create} onCancel={onClose} />
            </Suspense>
          </WindowBoundary>
        </>
      )}
    </Modal>
  )
}
