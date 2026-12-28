/** What follows a creation an approval policy holds: nothing was made, and where its request is. */
import { useNavigate } from 'react-router'
import { useTranslation } from 'react-i18next'
import { Icon } from '../atelier/Icon'
import { useRequestPath } from './held'

function ViewRequest({ path, onDone }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  return (
    <button type="button" className="btn primary" data-write="false" data-action="view-approval" onClick={() => { onDone(); navigate(path) }}>
      {t('certificates.issueForm.resultViewApproval')}
    </button>
  )
}

/** The body of a dialog once *held* came back; *copy*: the sentence, `approvals.sent.<copy>`. */
export function ApprovalSent({ held, name, copy, onClose }) {
  const { t } = useTranslation()
  const path = useRequestPath(held)
  return (
    <div data-testid="approval-sent">
      <div className="result-icon warn"><Icon name="clock" /></div>
      <h3 className="result-title">{t('approvals.sent.title')}</h3>
      <p className="result-copy" role="status">{t(`approvals.sent.${copy}`, { name, policy: held.policy_name || '' })}</p>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onClose}>{t('common.close')}</button>
        {path && <ViewRequest path={path} onDone={onClose} />}
      </div>
    </div>
  )
}
