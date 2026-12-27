/**
 * ApprovalsPage — Approval Request Management
 * View, approve, and reject certificate approval requests.
 */
import { Fragment, useState, useEffect, useCallback, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import {
  Stamp, CheckCircle, XCircle, Clock, Warning, User,
  ChatText, Gavel, Certificate, Funnel
} from '@phosphor-icons/react'
import {
  ResponsiveLayout, ResponsiveDataTable, Card, Button, Badge,
  Input, Modal, LoadingSpinner, Textarea
} from '../components'
import { approvalsService } from '../services'
import { useNotification } from '../contexts'
import { usePermission } from '../hooks'
import { useOpenEntity } from '../hooks/useOpenEntity'
import { formatDate, cn } from '../lib/utils'
import { showNotices } from '../lib/notices'
import { DecisionTerms, TermsSection } from './approvals/RequestTerms'
import { TERMS_CHANGED_PROBLEM } from './approvals/useRequestTerms'

// What a request asks for: labels resolved via t() inside component
const REQUEST_TYPES = {
  certificate: { labelKey: 'approvals.requestType.certificate', variant: 'info' },
  csr: { labelKey: 'approvals.requestType.csr', variant: 'info' },
  renewal: { labelKey: 'approvals.requestType.renewal', variant: 'success' },
  revocation: { labelKey: 'approvals.requestType.revocation', variant: 'danger' },
  ca_revocation: { labelKey: 'approvals.requestType.ca_revocation', variant: 'danger' },
  cross_revocation: { labelKey: 'approvals.requestType.cross_revocation', variant: 'danger' },
}

function RequestTypeBadge({ type, t }) {
  const known = REQUEST_TYPES[type]
  return <Badge variant={known?.variant || 'default'}>{known ? t(known.labelKey) : type}</Badge>
}

/** Every name a request asks for, of any type; first those that brought its policy. Plain text only. */
function RequestNames({ summary, t }) {
  const names = summary?.names || []
  const covered = new Set(summary?.trigger_names || [])
  const ordered = [...names.filter((n) => covered.has(n)), ...names.filter((n) => !covered.has(n))]
  return (
    <>
      {summary?.unreadable && <p role="alert" className="text-sm text-status-danger">{t('approvals.unreadable')}</p>}
      {names.length > 0 && (
        <div>
          <h4 className="text-sm font-semibold text-text-primary mb-2">{t('approvals.names', { total: names.length })}</h4>
          <ul aria-label={t('approvals.names', { total: names.length })} className="space-y-1 text-sm max-h-64 overflow-y-auto">
            {ordered.map((name) => (
              <li key={name} className="flex items-start justify-between gap-2">
                <span className="font-mono text-text-primary break-all">{name}</span>
                {covered.has(name) && <Badge variant="warning">{t('approvals.nameCovered')}</Badge>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}

/** What was asked for, where what will be issued is not known: only the lines it has. */
function AskedTerms({ summary, t }) {
  const template = summary?.template_name || (summary?.template_id ? `#${summary.template_id}` : '')
  const lines = [
    [t('approvals.summaryValidity'), summary?.validity_days],
    [t('certificates.template'), template],
    [t('common.keyType'), summary?.key_type],
    [t('common.organization'), summary?.organization?.join(', ')],
    [t('common.orgUnit'), summary?.organizational_unit?.join(', ')],
    [t('approvals.summarySubjectAttributes'), summary?.subject_attributes?.join(', ')],
    [t('customExtensions.title'), summary?.custom_extensions?.map((e) => (
      `${e.oid}${e.critical ? ` (${t('customExtensions.critical')})` : ''} ${e.value ?? ''}`)).join('\n')],
    ['OCSP Must-Staple', summary?.ocsp_must_staple ? t('common.yes') : ''],
    [t('approvals.summaryExtraEkus'), summary?.extra_ekus?.join(', ')],
  ].filter(([, value]) => value)
  return lines.map(([label, value]) => (
    <Fragment key={label}>
      <div className="text-text-tertiary">{label}</div>
      <div className="text-text-primary font-mono break-all whitespace-pre-line">{value}</div>
    </Fragment>
  ))
}

const STATUS_VARIANTS = {
  pending: 'warning',
  approved: 'success',
  rejected: 'danger',
  expired: 'default',
  cancelled: 'default',
}

const STATUS_ICONS = {
  pending: Clock,
  approved: CheckCircle,
  rejected: XCircle,
  expired: Warning,
  cancelled: XCircle,
}

export default function ApprovalsPage() {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning } = useNotification()
  const { canWrite } = usePermission()
  const openEntity = useOpenEntity()

  // Data
  const [requests, setRequests] = useState([])
  const [stats, setStats] = useState({ pending: 0, approved: 0, rejected: 0, total: 0 })
  const [loading, setLoading] = useState(true)

  // Filters
  const [statusFilter, setStatusFilter] = useState('pending')

  // Detail
  const [selectedRequest, setSelectedRequest] = useState(null)

  // Action modals
  const [actionModal, setActionModal] = useState(null) // { type: 'approve'|'reject', request }
  const [comment, setComment] = useState('')
  const [actionLoading, setActionLoading] = useState(false)
  // The digest of the terms read, null until they are: nothing is approved before
  const [digest, setDigest] = useState(null)
  const [round, setRound] = useState(0)

  const loadData = useCallback(async () => {
    try {
      setLoading(true)
      const [reqRes, statsRes] = await Promise.all([
        approvalsService.list(statusFilter),
        approvalsService.getStats(),
      ])
      setRequests(reqRes.data || [])
      setStats(statsRes.data || { pending: 0, approved: 0, rejected: 0, total: 0 })
    } catch (err) {
      showError(t('approvals.loadFailed'))
    } finally {
      setLoading(false)
    }
  }, [statusFilter, showError, t])

  useEffect(() => { loadData() }, [loadData])

  // Deep link from a notification e-mail: /approvals?id=N opens that request
  const [searchParams] = useSearchParams()
  const linkedId = searchParams.get('id')
  useEffect(() => {
    if (!linkedId || !/^\d+$/.test(linkedId)) return
    let cancelled = false
    approvalsService.getById(linkedId)
      .then(res => { if (!cancelled && res?.data) setSelectedRequest(res.data) })
      .catch(() => { if (!cancelled) showError(t('approvals.loadFailed')) })
    return () => { cancelled = true }
  }, [linkedId, showError, t])

  // Stats bar
  const statItems = useMemo(() => [
    {
      icon: Clock,
      label: t('approvals.pending'),
      value: stats.pending,
      variant: 'warning',
      filterValue: 'pending',
    },
    {
      icon: CheckCircle,
      label: t('approvals.approved'),
      value: stats.approved,
      variant: 'success',
      filterValue: 'approved',
    },
    {
      icon: XCircle,
      label: t('approvals.rejected'),
      value: stats.rejected,
      variant: 'danger',
      filterValue: 'rejected',
    },
    {
      icon: Stamp,
      label: t('approvals.total'),
      value: stats.total,
      variant: 'default',
      filterValue: 'all',
    },
  ], [stats, t])

  // Columns
  const columns = useMemo(() => [
    {
      key: 'id',
      header: '#',
      priority: 2,
      sortable: true,
      render: (val) => <span className="font-mono text-text-tertiary text-sm">#{val}</span>,
    },
    {
      key: 'request_type',
      header: t('common.type'),
      priority: 1,
      sortable: true,
      render: (val, row) => (
        <div>
          <RequestTypeBadge type={val} t={t} />
          {row.request_summary?.label && (
            <div className="text-xs text-text-tertiary mt-0.5 font-mono truncate max-w-48">
              {row.request_summary.label}
            </div>
          )}
        </div>
      ),
    },
    {
      key: 'requester_username',
      header: t('approvals.requester'),
      priority: 1,
      sortable: true,
      render: (val) => (
        <div className="flex items-center gap-1.5">
          <User size={14} className="text-text-tertiary" />
          <span className="text-text-primary">{val || '—'}</span>
        </div>
      ),
    },
    {
      key: 'policy_name',
      header: t('approvals.policy'),
      priority: 2,
      render: (val) => val ? (
        <div className="flex items-center gap-1.5">
          <Gavel size={14} className="text-text-tertiary" />
          <span className="text-text-secondary text-sm">{val}</span>
        </div>
      ) : <span className="text-text-tertiary">—</span>,
    },
    {
      key: 'status',
      header: t('common.status'),
      priority: 1,
      sortable: true,
      render: (val) => {
        const Icon = STATUS_ICONS[val] || Clock
        return (
          <Badge variant={STATUS_VARIANTS[val] || 'default'}>
            <Icon size={12} weight="fill" className="mr-1" />
            {val}
          </Badge>
        )
      },
    },
    {
      key: 'created_at',
      header: t('common.createdAt'),
      priority: 2,
      sortable: true,
      render: (val) => <span className="text-text-secondary text-sm">{formatDate(val)}</span>,
    },
  ], [t])

  // Row actions
  const rowActions = useCallback((row) => {
    if (row.status !== 'pending' || !canWrite('approvals')) return []
    return [
      {
        label: t('approvals.approve'),
        icon: CheckCircle,
        onClick: () => { setDigest(null); setActionModal({ type: 'approve', request: row }); setComment('') },
      },
      {
        label: t('approvals.reject'),
        icon: XCircle,
        variant: 'danger',
        onClick: () => { setActionModal({ type: 'reject', request: row }); setComment('') },
      },
    ]
  }, [canWrite, t])

  // Handle approve/reject
  const handleAction = async () => {
    if (!actionModal) return
    const { type, request: req } = actionModal

    if (type === 'reject' && !comment.trim()) {
      showError(t('approvals.commentRequired'))
      return
    }

    try {
      setActionLoading(true)
      let result
      if (type === 'approve') {
        result = await approvalsService.approve(req.id, comment || undefined, digest || undefined)
        if (result?.data?.certificate_issued && result.data.certificate?.revoked) {
          showSuccess(t('approvals.revocationPerformed'))
        } else if (result?.data?.certificate_issued) {
          showSuccess(t('approvals.certificateIssued'))
          showNotices(result, showWarning)
        } else if (result?.data?.request_closed) {
          // Nothing can satisfy the request any more: it was closed
          showError(t('approvals.requestClosed', { reason: result.data.issue_error || '' }))
        } else if (result?.data?.certificate_issued === false) {
          // The vote was not kept: the request stays pending for a retry
          showError(t('approvals.issuanceFailed', { reason: result.data.issue_error || '' }))
        } else {
          showSuccess(t('approvals.approvedSuccess'))
        }
      } else {
        await approvalsService.reject(req.id, comment)
        showSuccess(t('approvals.rejectedSuccess'))
      }
      setActionModal(null)
      setComment('')
      loadData()
      // What the approval issued: a certificate, or a CA for an intermediate request
      const issued = type === 'approve' && result?.data?.certificate_issued ? result.data.certificate : null
      if (issued?.id) openEntity('certificate', issued.id)
      else if (issued?.ca_id) openEntity('ca', issued.ca_id)
    } catch (err) {
      if (err?.data?.type === TERMS_CHANGED_PROBLEM) {
        // Read again in the same window, then decided
        showError(t('approvals.terms.changedMeanwhile'))
        setDigest(null)
        setRound((n) => n + 1)
        return
      }
      // The server says why (already closed by someone else, expired...);
      // the list is reloaded so the request shows its real state
      showError(err?.message || t('approvals.actionFailed'))
      loadData()
    } finally {
      setActionLoading(false)
    }
  }

  // Slide-over detail
  const slideOverContent = selectedRequest ? (
    <div className="p-4 space-y-4">
      {/* Status */}
      <div className="flex items-center gap-2">
        <Badge variant={STATUS_VARIANTS[selectedRequest.status]} size="lg">
          {selectedRequest.status}
        </Badge>
        <RequestTypeBadge type={selectedRequest.request_type} t={t} />
      </div>

      <TermsSection key={selectedRequest.id} req={selectedRequest} />

      <RequestNames summary={selectedRequest.request_summary} t={t} />

      {/* Request Info */}
      <div className="border-t border-border pt-3">
        <h4 className="text-sm font-semibold text-text-primary mb-2">{t('approvals.requestDetails')}</h4>
        <div className="grid grid-cols-2 gap-2 text-sm">
          <div className="text-text-tertiary">{t('approvals.requester')}</div>
          <div className="text-text-primary">{selectedRequest.requester_username || '—'}</div>
          <div className="text-text-tertiary">{t('approvals.policy')}</div>
          <div className="text-text-primary">{selectedRequest.policy_name || '—'}</div>
          {selectedRequest.request_summary && (
            <>
              <div className="text-text-tertiary">{t('approvals.summaryTarget')}</div>
              <div className="text-text-primary font-mono">
                {selectedRequest.request_summary.csr_id
                  ? `CSR #${selectedRequest.request_summary.csr_id}`
                  : selectedRequest.request_summary.target_ca_id
                    ? `CA #${selectedRequest.request_summary.target_ca_id}`
                    : selectedRequest.request_summary.certificate_id
                    ? `#${selectedRequest.request_summary.certificate_id}`
                    : (selectedRequest.request_summary.label || '—')}
                {selectedRequest.request_summary.label && (selectedRequest.request_summary.csr_id || selectedRequest.request_summary.certificate_id || selectedRequest.request_summary.target_ca_id)
                  ? ` (${selectedRequest.request_summary.label})` : ''}
              </div>
              {selectedRequest.request_summary.serial_number && (
                <>
                  <div className="text-text-tertiary">{t('approvals.summarySerial')}</div>
                  <div className="text-text-primary font-mono break-all">{selectedRequest.request_summary.serial_number}</div>
                </>
              )}
              {selectedRequest.request_summary.reason && (
                <>
                  <div className="text-text-tertiary">{t('revocation.reasonLabel')}</div>
                  <div className="text-text-primary">
                    {t(`revocation.reasons.${selectedRequest.request_summary.reason}`, selectedRequest.request_summary.reason)}
                  </div>
                </>
              )}
              {selectedRequest.request_summary.invalidity_at && (
                <>
                  <div className="text-text-tertiary">{t('approvals.summaryInvalidity')}</div>
                  <div className="text-text-primary">{formatDate(selectedRequest.request_summary.invalidity_at)}</div>
                </>
              )}
              {selectedRequest.request_summary.trigger === 'auto' && (
                <>
                  <div className="text-text-tertiary">{t('approvals.summaryTrigger')}</div>
                  <div className="text-text-primary">{t('approvals.triggerScheduler')}</div>
                </>
              )}
              {!selectedRequest.request_summary.terms && <AskedTerms summary={selectedRequest.request_summary} t={t} />}
              {selectedRequest.request_summary.extra_san?.length > 0 && (
                <>
                  <div className="text-text-tertiary">{t('approvals.summaryExtraSan')}</div>
                  <div className="text-text-primary font-mono break-all">{selectedRequest.request_summary.extra_san.join(', ')}</div>
                </>
              )}
            </>
          )}
          {selectedRequest.certificate_id && (
            <>
              <div className="text-text-tertiary">{t('approvals.certificateId')}</div>
              <div className="text-text-primary font-mono">#{selectedRequest.certificate_id}</div>
            </>
          )}
          <div className="text-text-tertiary">{t('common.createdAt')}</div>
          <div className="text-text-primary">{formatDate(selectedRequest.created_at)}</div>
          {selectedRequest.expires_at && (
            <>
              <div className="text-text-tertiary">{t('approvals.expiresAt')}</div>
              <div className="text-text-primary">{formatDate(selectedRequest.expires_at)}</div>
            </>
          )}
          {selectedRequest.resolved_at && (
            <>
              <div className="text-text-tertiary">{t('approvals.resolvedAt')}</div>
              <div className="text-text-primary">{formatDate(selectedRequest.resolved_at)}</div>
            </>
          )}
        </div>
      </div>

      {/* Requester Comment */}
      {selectedRequest.requester_comment && (
        <div className="border-t border-border pt-3">
          <h4 className="text-sm font-semibold text-text-primary mb-2">{t('approvals.requesterComment')}</h4>
          <p className="text-sm text-text-secondary bg-bg-tertiary rounded-lg p-3">
            {selectedRequest.requester_comment}
          </p>
        </div>
      )}

      {/* Approval History */}
      {selectedRequest.approvals?.length > 0 && (
        <div className="border-t border-border pt-3">
          <h4 className="text-sm font-semibold text-text-primary mb-2">{t('approvals.approvalHistory')}</h4>
          <div className="space-y-2">
            {selectedRequest.approvals.map((approval, idx) => (
              <div key={idx} className="flex items-start gap-2 text-sm bg-bg-tertiary rounded-lg p-3">
                {approval.action === 'approve'
                  ? <CheckCircle size={16} className="text-green-500 mt-0.5 shrink-0" weight="fill" />
                  : <XCircle size={16} className="text-red-500 mt-0.5 shrink-0" weight="fill" />
                }
                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-text-primary">{approval.username}</span>
                    <span className="text-text-tertiary text-xs">{formatDate(approval.timestamp)}</span>
                  </div>
                  {approval.outdated && <p className="status-warning-text mt-0.5">{t('approvals.terms.voteOutdated')}</p>}
                  {approval.comment && (
                    <p className="text-text-secondary mt-0.5">{approval.comment}</p>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Actions */}
      {selectedRequest.status === 'pending' && canWrite('approvals') && (
        <div className="border-t border-border pt-3 flex gap-2">
          <Button
            size="sm"
            onClick={() => { setDigest(null); setActionModal({ type: 'approve', request: selectedRequest }); setComment('') }}
          >
            <CheckCircle size={14} className="mr-1" /> {t('approvals.approve')}
          </Button>
          <Button
            size="sm"
            variant="danger"
            onClick={() => { setActionModal({ type: 'reject', request: selectedRequest }); setComment('') }}
          >
            <XCircle size={14} className="mr-1" /> {t('approvals.reject')}
          </Button>
        </div>
      )}
    </div>
  ) : null

  return (
    <>
      <ResponsiveLayout
        title={t('approvals.title')}
        subtitle={t('approvals.subtitle')}
        icon={Stamp}
        stats={statItems}
        activeStatFilter={statusFilter}
        onStatClick={(stat) => setStatusFilter(stat.filterValue || 'pending')}
        helpPageKey="approvals"
        slideOverOpen={!!selectedRequest}
        slideOverTitle={selectedRequest ? `#${selectedRequest.id}: ${REQUEST_TYPES[selectedRequest.request_type] ? t(REQUEST_TYPES[selectedRequest.request_type].labelKey) : selectedRequest.request_type}` : ''}
        slideOverContent={slideOverContent}
        onSlideOverClose={() => setSelectedRequest(null)}
        loading={loading}
      >
        <ResponsiveDataTable
          data={requests}
          columns={columns}
          loading={loading}
          selectedId={selectedRequest?.id}
          onRowClick={setSelectedRequest}
          rowActions={rowActions}
          searchable
          searchPlaceholder={t('approvals.searchPlaceholder')}
          searchKeys={['requester_username', 'policy_name', 'request_type', 'status']}
          sortable
          defaultSort={{ key: 'created_at', direction: 'desc' }}
          emptyIcon={Stamp}
          emptyTitle={t('approvals.noRequests')}
          emptyDescription={t('approvals.noRequestsDesc')}
        />
      </ResponsiveLayout>

      {/* Approve/Reject Modal */}
      <Modal
        open={!!actionModal}
        onOpenChange={(open) => { if (!open) { setActionModal(null); setComment('') } }}
        title={actionModal?.type === 'approve' ? t('approvals.approveRequest') : t('approvals.rejectRequest')}
        size="md"
      >
        <div className="p-4 space-y-4">
          <div className="flex items-center gap-2 text-sm">
            {actionModal?.type === 'approve'
              ? <CheckCircle size={20} className="text-green-500" weight="fill" />
              : <XCircle size={20} className="text-red-500" weight="fill" />
            }
            <span className="text-text-primary">
              {actionModal?.type === 'approve'
                ? t('approvals.approveConfirm', { id: actionModal?.request?.id })
                : t('approvals.rejectConfirm', { id: actionModal?.request?.id })
              }
            </span>
          </div>

          {actionModal && <DecisionTerms key={`${actionModal.request.id}:${round}`} req={actionModal.request} onRead={setDigest} />}
          <RequestNames summary={actionModal?.request?.request_summary} t={t} />

          <Textarea
            label={t('approvals.comment')}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder={actionModal?.type === 'reject'
              ? t('approvals.rejectReasonPlaceholder')
              : t('approvals.commentPlaceholder')
            }
            rows={3}
            required={actionModal?.type === 'reject'}
          />

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="secondary" onClick={() => { setActionModal(null); setComment('') }}>
              {t('common.cancel')}
            </Button>
            <Button
              variant={actionModal?.type === 'approve' ? 'primary' : 'danger'}
              onClick={handleAction}
              disabled={actionLoading || (actionModal?.type === 'reject' ? !comment.trim() : digest === null)}
            >
              {actionLoading ? <LoadingSpinner size="sm" /> : (
                actionModal?.type === 'approve' ? t('approvals.approve') : t('approvals.reject')
              )}
            </Button>
          </div>
        </div>
      </Modal>
    </>
  )
}
