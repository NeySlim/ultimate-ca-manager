import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { AtelierDialog, Btn, Notice } from '../../components/atelier'

// The end of a restore: what came back and what happens next in a sentence, what is left to do, the rest
// folded. With nothing to read it reloads by itself; otherwise it stays until closed.
export default function RestoreReport({ data, onClose }) {
  const { t } = useTranslation()
  const lines = Array.isArray(data?.todo) ? data.todo : []
  // The lines that only tell what was done (an older job's report names none)
  const info = Array.isArray(data?.todo_info) ? data.todo_info : []
  const todo = lines.filter((line) => !info.includes(line))
  // An archive with no section changed nothing: no restart was asked.
  const restored = !!data && (data.restart_requested !== undefined || (data.sections_carried || []).length > 0)

  // A restart not obtained is an instruction the operator must read: no reload under it
  const restartByHand = data?.restart_requested === false

  useEffect(() => {
    if (!data || lines.length || restartByHand) return undefined
    const timer = setTimeout(() => window.location.reload(), 2000)
    return () => clearTimeout(timer)
  }, [data, lines.length, restartByHand])

  if (!data) return null
  const close = () => { onClose(); window.location.reload() }

  return (
    <AtelierDialog title={t('settings.restoreReportTitle')} size="narrow" onClose={close}>
      <p>
        {restored
          ? t('settings.backupRestored', { users: data.users || 0, cas: data.cas || 0, certs: data.certificates || 0 })
          : t('settings.restoreReportNothingRestored')}
      </p>
      {restored && data.restart_requested && <p>{t('settings.restoreReportRestartRequested')}</p>}
      {restored && !data.restart_requested && (
        <Notice tone="warn">{t('settings.restoreReportRestartManual', { detail: data.restart_detail || '' })}</Notice>
      )}
      {todo.length > 0 && (
        <Notice tone="warn">
          <strong>{t('settings.restoreReportTodo')}</strong>
          <ul className="restore-todo">{todo.map((line, i) => <li key={i}>{line}</li>)}</ul>
        </Notice>
      )}
      {info.length > 0 && (
        <details className="restore-details">
          <summary>{t('settings.restoreReportDetails', { count: info.length })}</summary>
          <ul className="restore-todo">{info.map((line, i) => <li key={i}>{line}</li>)}</ul>
          <Link to="/audit" className="text-link" data-link="">{t('settings.restoreReportAuditLink')}</Link>
        </details>
      )}
      <div className="modal-actions">
        <Btn tone="primary" write={false} onClick={close}>{t('common.close')}</Btn>
      </div>
    </AtelierDialog>
  )
}
