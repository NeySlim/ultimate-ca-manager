/** Asks an outside authority for a certificate, after a trial run (preflight) when the operator wants one. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Pill, RecordList, RecordRow } from '../../../components/atelier'
import { Modal } from '../../../components/atelier/Form'
import { useNotification } from '../../../contexts'
import { acmeService } from '../../../services'
import RequestCertificateForm from '../RequestCertificateForm'

export default function RequestCertificateDialog({ data, onClose, onRequested }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning, showInfo } = useNotification()
  const { settings, providers, accounts } = data
  const [trying, setTrying] = useState(false)
  const [report, setReport] = useState(null)

  const request = async (body) => {
    try {
      const { data: answer = {} } = await acmeService.requestCertificate(body)
      if (answer.challenge_warning) showWarning(answer.challenge_warning)
      else if (answer.manual_dns) showInfo(t('acme.certificateRequestByHand'))
      else if (answer.auto_polling) showInfo(t('acme.certificateRequestAutoPolling'))
      else showSuccess(t('acme.certificateRequestCreated'))
      onRequested(answer.order)
    } catch (error) {
      showError(error.message || t('acme.certificateRequestFailed'))
    }
  }
  const preflight = async (body) => {
    setTrying(true)
    try {
      const { data: result = {} } = await acmeService.preflightCertificate(body)
      setReport(result)
      if (result.ok) showSuccess(t('acme.preflightPassed'))
      else showWarning(t('acme.preflightFailed'))
    } catch (error) {
      showError(error.message || t('acme.preflightError'))
    } finally {
      setTrying(false)
    }
  }
  return (
    <>
      <Modal open onClose={onClose} title={t('acme.requestCertificateTitle')} size="lg" testId="acme-request-dialog">
        <RequestCertificateForm onSubmit={request} onPreflight={preflight} onCancel={onClose} dnsProviders={providers} caAccounts={accounts}
          defaultEnvironment={settings.environment || 'staging'} defaultEmail={settings.email || ''} defaultKeyType={settings.key_type} preflightLoading={trying} />
      </Modal>
      {report && <PreflightReport report={report} onClose={() => setReport(null)} />}
    </>
  )
}

function PreflightReport({ report, onClose }) {
  const { t } = useTranslation()
  const records = report.txt_records || []
  return (
    <Modal open onClose={onClose} size="lg" testId="acme-preflight-dialog"
      title={t(report.ok ? 'acme.preflightPassedTitle' : 'acme.preflightFailedTitle')} subtitle={t('acme.preflightStagingNote')}>
      <RecordList>
        {(report.steps || []).map((step) => (
          <RecordRow key={step.name} title={step.label} meta={step.detail || undefined}
            badge={<Pill tone={step.status === 'pass' ? 'good' : 'bad'} label={t(step.status === 'pass' ? 'common.states.ok' : 'common.states.failed')} />}
            extra={step.data?.txt_records?.length > 0 && step.data.txt_records.map((rec) => (
              <span key={rec.name} className="rl-meta mono">{rec.name}<br />{rec.value}</span>
            ))} />
        ))}
      </RecordList>
      {records.length > 0 && (
        <section style={{ marginTop: 18 }}>
          <h3 className="section-title">{t('acme.preflightTxtRecords')}</h3>
          <RecordList>
            {records.map((rec) => <RecordRow key={rec.name} title={<span className="mono">{rec.name}</span>} meta={<span className="mono">{rec.value}</span>} />)}
          </RecordList>
        </section>
      )}
      <div className="modal-actions">
        <button type="button" className="btn primary" data-action="close-modal" data-write="false" onClick={onClose}>{t('common.close')}</button>
      </div>
    </Modal>
  )
}
