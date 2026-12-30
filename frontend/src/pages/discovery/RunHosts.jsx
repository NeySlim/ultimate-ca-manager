/**
 * What a scan made of each host (#531): the outcomes counted, each one narrowing the list under them,
 * then the hosts, the reason in words and the certificate read. Read again while the scan runs.
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ActionMenu, Facts, FilterChips, Notice, Pill, RecordList, RecordRow, SearchField, TableFooter, TextLink, Toolbar } from '../../components/atelier'
import { useNotification } from '../../contexts'
import { discoveryService } from '../../services'
import { downloadBlob } from '../../lib/utils'
import { HOST_REASONS, HOST_TONES, cnOf, hostReason } from './discoveryModel'

const PER_PAGE = 50
export const POLL_MS = 3000

function HostRow({ host, onOpenFound }) {
  const { t } = useTranslation()
  const cert = host.certificate
  const how = HOST_REASONS[host.outcome]
  const reason = !how?.plain && hostReason(host)
  const address = `${host.target}:${host.port}`
  const name = host.sni_hostname || (cert?.dns_hostname !== host.target && cert?.dns_hostname)
  const what = reason ? t(reason) : cert ? cnOf(cert.subject) || cert.subject : !how && t('discovery.hosts.certificateGone')
  return (
    <RecordRow data-outcome={host.outcome}
      title={cert ? <TextLink onClick={() => onOpenFound(cert.id)}><span className="mono">{address}</span></TextLink> : <span className="mono">{address}</span>}
      meta={[what, name !== what && name].filter(Boolean).join(' · ')}
      extra={host.error && how?.detail && <span className="rl-meta mono">{host.error}</span>}
      badge={<Pill tone={HOST_TONES[host.outcome] || 'muted'} label={t(`discovery.hosts.outcome.${host.outcome}`)} />} />
  )
}

export function RunHosts({ run, onOpenFound }) {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const [outcome, setOutcome] = useState('')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [read, setRead] = useState(null)
  const [failed, setFailed] = useState(false)
  const [tick, setTick] = useState(0)
  const now = read?.run ?? run
  const running = now.status === 'running'
  const search = query.trim()

  // Only the latest request's answer is applied; what was read stays shown until the next one.
  // While the scan runs, the next read waits for the answer to this one: a slow server is never read in vain
  const latest = useRef(0)
  useEffect(() => {
    const request = ++latest.current
    let timer
    const again = (status) => { if (status === 'running') timer = setTimeout(() => setTick((n) => n + 1), POLL_MS) }
    Promise.all([
      discoveryService.getRun(run.id),
      discoveryService.getRunHosts(run.id, { page, per_page: PER_PAGE, sort_by: 'outcome', outcome: outcome || undefined, search: search || undefined }),
    ]).then(([one, hosts]) => {
      if (request !== latest.current) return
      setFailed(false)
      setRead({ run: one.data, items: hosts.data.items, total: hosts.data.total })
      again(one.data.status)
    }).catch(() => {
      if (request !== latest.current) return
      setFailed(true)
      again(run.status)
    })
    return () => { latest.current += 1; clearTimeout(timer) }
  }, [run.id, run.status, page, outcome, search, tick])

  const outcomes = now.outcomes
  const present = Object.keys(HOST_TONES).filter((o) => outcomes?.[o])
  const total = present.reduce((sum, o) => sum + outcomes[o], 0)
  const kept = read?.run.hosts_kept
  const exportAs = async (format) => {
    const params = { outcome: outcome || undefined, search: search || undefined }
    try {
      downloadBlob(await discoveryService.exportRunHosts(run.id, format, params), `discovery_scan_${run.id}_hosts.${format}`)
    } catch (err) {
      showError(err?.message || t('discovery.exportFailed'))
    }
  }

  if (failed && !read) return <Notice tone="bad">{t('discovery.hosts.loadFailed')}</Notice>
  if (!read) return <p className="muted small" role="status">{t('common.loading')}</p>
  if (!kept) {
    return (
      <div className="module-detail">
        <Notice>{t(!outcomes ? 'discovery.hosts.notRecorded' : total ? 'discovery.hosts.notKept' : 'discovery.hosts.noneRecorded')}</Notice>
        {present.length > 0 && <Facts items={present.map((o) => ({ label: t(`discovery.hosts.outcome.${o}`), value: outcomes[o] }))} />}
      </div>
    )
  }
  const pages = Math.max(1, Math.ceil(read.total / PER_PAGE))
  return (
    <div className="run-hosts">
      <FilterChips label={t('discovery.hosts.filter')} active={outcome} onChange={(o) => { setOutcome(o); setPage(1) }}
        views={[{ id: '', label: t('common.all'), count: total },
          ...present.map((o) => ({ id: o, label: t(`discovery.hosts.outcome.${o}`), count: outcomes[o] }))]} />
      <Toolbar>
        <SearchField id="run-hosts-search" name="hosts" label={t('discovery.hosts.search')} placeholder={t('discovery.hosts.search')}
          value={query} onChange={(v) => { setQuery(v); setPage(1) }} />
        <ActionMenu id="run-hosts-export" quiet={false} label={t('discovery.hosts.export')} name={t('discovery.hosts.tab')}
          items={['csv', 'json'].map((f) => ({ id: f, icon: 'download', label: t('discovery.hosts.exportAs', { format: f.toUpperCase() }), onClick: () => exportAs(f) }))} />
      </Toolbar>
      {HOST_REASONS[outcome]?.plain && <p className="muted small">{t(HOST_REASONS[outcome].key)}</p>}
      <RecordList label={t('discovery.hosts.tab')} empty={t(running && !total ? 'discovery.hosts.none' : 'table.noResults')}>
        {read.items.map((h) => <HostRow key={h.id} host={h} onOpenFound={onOpenFound} />)}
      </RecordList>
      {read.total > 0 && (
        <TableFooter range={t('table.range', { start: (page - 1) * PER_PAGE + 1, end: Math.min(page * PER_PAGE, read.total), total: read.total })}
          pagination={pages > 1 ? { page, pages, onPage: setPage } : undefined} />
      )}
    </div>
  )
}
