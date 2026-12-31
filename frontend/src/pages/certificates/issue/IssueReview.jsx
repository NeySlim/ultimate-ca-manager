/** The Review step: the request about to be sent, read from its body, and the button that sends it. */
import { Fragment, useEffect, useRef } from 'react'
import { Icon } from '../../../components/atelier/Icon'
import { Facts } from '../../../components/atelier/Detail'
import { CabfRefusal } from '../../../components/cabf/CabfRefusal'
import { LONG_ROWS, P, templateSubject, templateType } from './issueForm'
import { describeRequest } from './describeRequest'

export function IssueReview({
  t, request, templates, template, cas, ekuLabel, defaultEkus, appliedUsages, approval, submitError, issuing, onBack, onIssue, onCancel, titleRef, submitRef, administrator = false,
}) {
  const { title, rows } = describeRequest(request, {
    t, templates, cas, ekuLabel, defaultEkus, appliedUsages, defaults: { cert_type: templateType(template), subject: templateSubject(template) },
  })
  // A refusal comes below the summary, under the buttons that stay at the foot of the window: brought into view,
  // again when a late answer of the server lengthens the summary above it
  const refused = useRef(null)
  const summaryLines = rows.reduce((n, r) => n + r.lines.length, 0)
  useEffect(() => { if (submitError) refused.current?.scrollIntoView?.({ block: 'center' }) }, [submitError, summaryLines])
  const fields = new Set(rows.flatMap((r) => r.fields))
  const action = request.kind === 'csr' ? `${P}signAction` : `${P}issueAction`
  return (
    <>
      <div className="review-summary" data-testid="issue-review" data-fields={[...fields].join(' ')}>
        <h3 ref={titleRef} tabIndex={-1}>{title}</h3>
        <Facts items={rows.map((r) => {
          const row = { key: r.id, label: r.label, 'data-row': r.id }
          // A row that only says "none" is an absent value, short, beside its term
          if (r.lines.length === 1 && r.lines[0].muted === true) return { ...row, absent: r.lines[0].text }
          return {
            ...row,
            long: LONG_ROWS.has(r.id),
            value: r.lines.map((l, i) => (
              <Fragment key={i}>{i > 0 && <br />}{l.mono ? <span className="mono">{l.text}</span> : l.muted === true ? <span className="muted">{l.text}</span> : l.text}
                {typeof l.muted === 'string' && l.muted && <span className="muted">{l.muted}</span>}</Fragment>
            )),
          }
        })} />
      </div>
      {approval !== null ? (
        <div className="notice warn" style={{ marginTop: 18, marginBottom: 0 }} role="status" data-testid="approval-sent">
          <Icon name="warning" />
          <span>{t(`${P}approvalSent`, { policy: approval })}</span>
        </div>
      ) : (
        <div className="notice" style={{ marginTop: 18, marginBottom: 0 }}>
          <Icon name="help" />
          <span>{t(`${P}${administrator ? 'reviewNoteAdmin' : 'reviewNote'}`)}</span>
        </div>
      )}
      {submitError?.refusal && (
        <div ref={refused} style={{ marginTop: 18 }}><CabfRefusal refusal={submitError.refusal} t={t} /></div>
      )}
      {submitError && !submitError.refusal && (
        <div ref={refused} className="notice bad" style={{ marginTop: 18, marginBottom: 0 }} role="alert" data-testid="issue-error">
          <Icon name="warning" /><span>{submitError}</span>
        </div>
      )}
      <span className="sr-only" role="status">{issuing ? t(`${P}issuing`) : ''}</span>
      <div className="modal-actions">
        {approval !== null ? (
          <button type="button" className="btn primary" onClick={onCancel}>{t('common.close')}</button>
        ) : (
          <>
            <button type="button" className="btn" onClick={onBack} disabled={issuing}>
              <Icon name="left" />{t(`${P}back`)}
            </button>
            {/* Its words stay while the request is out, so Modify does not slide; the wait is told aloud */}
            <button type="button" ref={submitRef} className="btn primary" data-write="" onClick={onIssue} disabled={issuing}
              aria-busy={issuing ? 'true' : undefined} data-testid="issue-submit">
              <Icon name="check" />{t(action)}
            </button>
          </>
        )}
      </div>
    </>
  )
}
