/**
 * The report of an OPNsense import that returned messages (#504): the counts, then the typed
 * messages by group, refusals first and all shown, rows already present folded.
 */
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Icon, Pill, RecordList, RecordRow } from '../../components/atelier'
import { useCanOpenEntity } from '../../hooks/useOpenEntity'

const GROUPS = [
  { kind: 'refused', label: 'groupRefused', open: true },
  { kind: 'note', label: 'groupNotes', open: true },
  { kind: 'held', label: 'groupHeld', open: false, step: 10 },
]
// Codes whose params.reason is a free English text from the check, shown as it is under the motif
const FREE_REASON = new Set(['unreadable_certificate', 'ambiguous_target', 'pending_weak_key', 'pending_refused',
  'cross_certificate_refused', 'weak_key', 'key_refused', 'compromised_key', 'completion_warning',
  'cross_compromised', 'cross_key_weak'])
// Codes naming params.target: a target named as the row is told by codesSameTarget, without the name
const SAME_TARGET = new Set(['pending_weak_key', 'pending_key_mismatch', 'pending_offline', 'pending_key_changed',
  'pending_changed', 'pending_deleted', 'pending_later_held', 'pending_refused', 'held_meanwhile', 'completion_warning',
  'cross_compromised',
  'cross_key_unavailable', 'cross_key_unreadable', 'cross_key_weak', 'cross_key_conflict', 'cross_key_mismatch'])
// Two names are the same once a final ' [OPNsense]' the appliance appends is dropped
const bare = (name) => (name || '').replace(/ \[OPNsense\]$/, '')
const sameName = (a, b) => Boolean(a && b) && bare(a) === bare(b)

function ReportGroup({ kind, label, open: initial, step, children }) {
  const [open, setOpen] = useState(initial)
  const body = `opnsense-report-${kind}`
  return (
    <section className="opn-report-group" data-group={kind}>
      <h3>
        <button type="button" className="opn-report-toggle" aria-expanded={open} aria-controls={body} onClick={() => setOpen((v) => !v)}>
          <Icon name={open ? 'down' : 'right'} />{label}
        </button>
      </h3>
      <div id={body} hidden={!open}><RecordList label={label} step={step}>{children}</RecordList></div>
    </section>
  )
}

/** report: { imported, completed, skipped, messages: typed entries, or null with lines: [string] } */
export function OpnsenseReportDialog({ report, onClose, onOpen }) {
  const { t } = useTranslation()
  const canOpen = useCanOpenEntity()
  const opened = useRef(false)
  const k = (key, opts) => t(`importExport.opnsense.report.${key}`, opts)
  const typed = report.messages
  const refused = typed ? typed.filter((m) => m.kind === 'refused').length : 0

  // Closed, focus left to the inspector, only once the record was opened
  const open = (type, id) => {
    if (!onOpen?.(type, id)) return
    opened.current = true
    onClose()
  }

  const row = (entry, i) => {
    const params = entry.params || {}
    const isCa = entry.type === 'ca'
    // The server names a held record only within the read scope; a CA is linked when its scope covers it
    const openable = entry.held && canOpen(isCa ? 'ca' : 'certificate', entry.held.id)
    const sameHeld = entry.held && sameName(entry.held.name, entry.name)
    // The record held is told by its link, or by its name when another; else the motif says it
    let heldLine = null
    if (openable) {
      heldLine = (
        <button type="button" className="text-link" data-write="false" onClick={() => open(entry.type, entry.held.id)}>
          {sameHeld ? k(isCa ? 'openHeldCa' : 'openHeldCertificate')
            : k(isCa ? 'heldAsCa' : 'heldAsCertificate', { name: entry.held.name })}
        </button>
      )
    } else if (entry.held && !sameHeld) {
      heldLine = <span className="rl-meta">{k(isCa ? 'heldAsCa' : 'heldAsCertificate', { name: entry.held.name })}</span>
    }
    const codes = SAME_TARGET.has(entry.code) && sameName(params.target, entry.name) ? 'codesSameTarget' : 'codes'
    const motif = heldLine && entry.code === 'ca_held' ? null
      : t(`importExport.opnsense.report.${codes}.${entry.code}`, { ...params, defaultValue: entry.text })
    const reason = FREE_REASON.has(entry.code) && params.reason
    return (
      <RecordRow key={i} data-kind={entry.kind} title={entry.name || '—'}
        badge={<span className="chip">{k(isCa ? 'typeCa' : 'typeCertificate')}</span>}
        meta={motif}
        extra={<>
          {reason && <span className="rl-meta opn-report-reason">{reason}</span>}
          {heldLine}
        </>} />
    )
  }

  return (
    <AtelierDialog title={t('importExport.opnsense.reportTitle')} size="narrow" onClose={onClose} testId="opnsense-report"
      returnTo="test-opnsense" skipReturn={() => opened.current}>
      <div className="opn-report-counts">
        <Pill label={k('countImported', { count: report.imported })} tone={report.imported ? 'good' : 'muted'} icon="upload" />
        {report.completed > 0 && <Pill label={k('countCompleted', { count: report.completed })} tone="good" />}
        <Pill label={k('countSkipped', { count: report.skipped })} tone="muted" />
      </div>
      {refused > 0 && <div className="notice warn"><Icon name="warning" /><span>{k('refusedNotice', { count: refused })}</span></div>}
      {typed ? GROUPS.map((group) => {
        const entries = typed.filter((m) => m.kind === group.kind)
        if (!entries.length) return null
        return (
          <ReportGroup key={group.kind} kind={group.kind} label={k(group.label, { count: entries.length })}
            open={group.open} step={group.step}>
            {entries.map(row)}
          </ReportGroup>
        )
      }) : (
        <RecordList label={k('groupMessages', { count: report.lines.length })}>
          {report.lines.map((line, i) => <li key={i}><div className="rl-main"><span>{line}</span></div></li>)}
        </RecordList>
      )}
      <div className="modal-actions">
        <button type="button" className="btn primary" data-write="false" data-action="close-modal" onClick={onClose}>{t('common.close')}</button>
      </div>
    </AtelierDialog>
  )
}
