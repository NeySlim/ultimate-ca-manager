/**
 * A failed test in an assistant: the alert (« Le test a échoué : <message> », or the caller's `heading`,
 * then its `children`; a `reason` is said from the translated table, `message` kept as the answer), and the two ways on, Corriger and Continuer quand même, held while `busy`;
 * `continueWrite` marks Continuer as a write for the write guard when going on creates something.
 */
import { useTranslation } from 'react-i18next'
import { Btn } from './Btn'
import { Notice } from './Form'
import { reasonText } from '../../services/connectionTest'

export function TestVerdict({ message, reason, heading, onFix, onContinue, busy = false, continueWrite = false, children }) {
  const { t } = useTranslation()
  return (
    <>
      <Notice tone="bad" role="alert">{heading ?? t('atelier.wizard.testFailed', { message: reason ? reasonText(t, reason, message) : message })}{children}</Notice>
      <div className="actions">
        <Btn icon="left" onClick={onFix} disabled={busy || undefined}>{t('atelier.wizard.fix')}</Btn>
        <Btn icon="right" write={continueWrite || undefined} onClick={onContinue} disabled={busy || undefined}>{t('atelier.wizard.continueAnyway')}</Btn>
      </div>
    </>
  )
}

export default TestVerdict
