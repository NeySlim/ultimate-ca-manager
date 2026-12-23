/** The secret the QR code of a TOTP enrolment holds, to type or paste in an app that cannot scan it. */
import { useTranslation } from 'react-i18next'
import { useClipboard } from '../hooks/useClipboard'
import { TextLink } from './atelier/Btn'
import { Input } from './atelier/Form'

export function TotpSecret({ id, secret }) {
  const { t } = useTranslation()
  const { copy, copied } = useClipboard()
  if (!secret) return null
  return (
    <Input id={id} full mono readOnly label={t('account.totpSecret')} value={secret} onFocus={(e) => e.target.select()}
      after={<div>
        <TextLink onClick={() => copy(secret)}><span aria-live="polite">{copied ? t('common.copied') : t('common.copy')}</span></TextLink>
      </div>} />
  )
}
