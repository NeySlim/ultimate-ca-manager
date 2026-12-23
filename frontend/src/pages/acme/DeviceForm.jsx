import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../../components/atelier'
import { Input, Textarea, ToggleSwitch } from '../../components/atelier/Form'
import { acmeService } from '../../services'
import { useNotification } from '../../contexts'
import { useInFlight } from '../../hooks/useInFlight'

// The CN of a certificate holds 64 bytes of UTF-8, not 64 characters
const NAME_BYTES = 64
// Names are typed one per line or comma separated
const names = (text) => text.split(/[\s,;]+/).filter(Boolean)

/** One authorized device: its number never changes, everything its certificates carry does (#515). */
export default function DeviceForm({ device, onClose, onSaved }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const [form, setForm] = useState({
    identifier: device?.identifier || '', name: device?.name || '', enabled: device?.enabled ?? true,
    san_dns: (device?.san_dns || []).join('\n'), san_email: (device?.san_email || []).join('\n'),
  })
  const [errors, setErrors] = useState({})
  const [saving, run] = useInFlight()
  const set = (key) => (e) => { const v = e?.target ? e.target.value : e; setForm((f) => ({ ...f, [key]: v })); setErrors((x) => ({ ...x, [key]: undefined })) }

  const submit = (e) => {
    e.preventDefault()
    run(async () => {
      const missing = Object.fromEntries(['identifier', 'name'].filter((k) => !form[k].trim()).map((k) => [k, t('common.required')]))
      if (Object.keys(missing).length) { setErrors(missing); return }
      if (new TextEncoder().encode(form.name.trim()).length > NAME_BYTES) { setErrors({ name: t('acme.devices.nameTooLong', { max: NAME_BYTES }) }); return }
      const body = { name: form.name, enabled: form.enabled, san_dns: names(form.san_dns), san_email: names(form.san_email) }
      try {
        if (device) await acmeService.updateDevice(device.id, body)
        else await acmeService.createDevice({ ...body, identifier: form.identifier })
        showSuccess(t(device ? 'acme.devices.updated' : 'acme.devices.added'))
        onSaved()
      } catch (error) {
        const field = error.data?.details?.field
        if (field) setErrors({ [field]: error.message })
        else showError(error.message || t('acme.devices.saveFailed'))
      }
    })
  }

  return (
    <form noValidate onSubmit={submit}>
      <div className="form-fields">
        <Input id="acme-device-identifier" full mono label={t('acme.devices.identifier')} value={form.identifier} onChange={set('identifier')} error={errors.identifier}
          disabled={!!device} maxLength={255} helperText={t('acme.devices.identifierHint')} data-autofocus={device ? undefined : ''} />
        <Input id="acme-device-name" full label={t('acme.devices.name')} value={form.name} onChange={set('name')} error={errors.name} maxLength={NAME_BYTES}
          helperText={t('acme.devices.nameHint')} data-autofocus={device ? '' : undefined} />
        <Textarea id="acme-device-dns" mono rows={2} label={t('acme.devices.sanDns')} value={form.san_dns} onChange={set('san_dns')} error={errors.san_dns} helperText={t('acme.devices.sanHint')} />
        <Textarea id="acme-device-email" mono rows={2} label={t('acme.devices.sanEmail')} value={form.san_email} onChange={set('san_email')} error={errors.san_email} />
        <ToggleSwitch id="acme-device-state" label={t('acme.devices.authorizedLabel')} description={t('acme.devices.authorizedDesc')} checked={form.enabled} onChange={set('enabled')} />
      </div>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onClose}>{t('common.cancel')}</button>
        <button type="submit" className="btn primary" disabled={saving || undefined} aria-busy={saving || undefined}><Icon name="check" />{t(device ? 'common.update' : 'acme.devices.add')}</button>
      </div>
    </form>
  )
}
