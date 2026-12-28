/**
 * GET /dashboard/queue: chips per type, what this account can act on by urgency (six shown, the
 * others folded), then the rows only to watch. An account that acts on nothing has only the latter.
 */
import { Suspense, lazy, useContext, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'
import { Icon, QueueDue } from '../atelier'
import { acmeService, certificatesService, crlService, deployService, overviewService } from '../../services'
import { usePermission } from '../../hooks/usePermission'
import { listHref } from '../../lib/overviewFilters'
import { GROUP_OF, QUEUE_GROUPS, SINCE_KINDS, UNDATED_KINDS, actsOn, isWatch, onlyWatches, queueCause, queueSplit, toAct } from '../../lib/overviewQueue'
import { requestTitle, requestedLine } from '../../lib/approvalNaming'
import { confirmMscaRenewal } from '../../lib/renewalPrompt'
import { compactAgo, compactDue, dueTone } from '../../lib/relativeTime'
import { DAY_MS, countdownShare } from '../../lib/overviewQueue'
import { formatDate } from '../../lib/utils'
import { serverMs } from '../../lib/serverTime'
import { cabfRefusalOf } from '../../lib/cabf'
import { showCabfRefusal } from '../../lib/cabfReport'
import { OverviewCard, OverviewContext, num, useCardData } from './shared'

const IssueCertificateDialog = lazy(() => import('../../pages/certificates/IssueCertificateDialog').then((m) => ({ default: m.IssueCertificateDialog })))

const RevokeExposed = lazy(() => import('./RevokeExposed'))

const VISIBLE = 6
// The most rows the server sends at once
const QUEUE_LIMIT = 100
// The mockup's queueTypes icons; a group the mockup has not (deployments) takes the server icon
const GROUP_ICON = { renew: 'refresh', acme: 'warning', request: 'approve', crl: 'crl', ca: 'shield', deploy: 'server', mail: 'send' }
// The mockup colours its kind pill by data-type: its approval type is the product's request group
const TYPE_OF = { request: 'approval' }
const REVIEW_KINDS = ['approval_pending', 'scep_request_pending', 'key_recovery_pending']

/**
 * The operations the API offers on a queue row, inside the page (its notifier); any other row
 * links to its object. A failed relaunch or publication leaves a message with Réessayer.
 */
function useRowActions(reload) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const notify = useContext(OverviewContext)?.notify
  const { hasPermission, canAny } = usePermission()
  const [busy, setBusy] = useState(null)
  // The certificate whose renewal form is open
  const [renewing, setRenewing] = useState(null)
  // The one revoked instead, its key exposed; `n` opens it anew each time
  const [exposed, setExposed] = useState(null)
  const done = (message, type) => {
    notify.showSuccess(message)
    window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type } }))
    reload()
  }
  const run = (item, work, again = false) => {
    const go = async () => {
      if (busy) return
      setBusy(`${item.kind}-${item.id}`)
      try {
        await work()
      } catch (error) {
        // A renewal the CA/Browser Forum mode refused lists its violations (#483)
        const refusal = cabfRefusalOf(error)
        if (refusal && notify.showConfirm) {
          showCabfRefusal(refusal, notify, t)
          return
        }
        const message = error?.message || t('overview.queue.actionFailed')
        // Only an operation the user may start again by hand offers to (the server keeps its own guards)
        notify.showError(message, again ? { action: { label: t('overview.queue.again'), onClick: () => go() } } : undefined)
      } finally {
        setBusy(null)
      }
    }
    return go
  }
  const actionOf = (item) => {
    if (!notify) return null
    // The row names no CA: a renewal held on some CAs is offered, the server judges this one (#464)
    if (['manual_renewal_due', 'auto_renewal_failed'].includes(item.kind) && (canAny ? canAny('write:certificates') : hasPermission('write:certificates'))) {
      return { icon: 'renew', label: t('common.renew'), run: run(item, async () => {
        const cert = (await certificatesService.getById(item.id))?.data
        if (cert?.source !== 'msca') { setRenewing(cert); return }
        if (!await confirmMscaRenewal(cert, { ...notify, t })) return
        await certificatesService.renew(item.id, {})
        done(t('certificates.renewed'), 'certificate')
      }) }
    }
    if (item.kind === 'acme_client_renewal_failed' && hasPermission('write:acme')) {
      return { icon: 'refresh', label: t('overview.queue.retry'), run: run(item, async () => {
        await acmeService.renewOrder(item.id)
        done(t('overview.queue.retried'), 'certificate')
      }, true) }
    }
    // The server names the deliveries to retry to who reads the deployments
    if (item.deliveries?.length && hasPermission('write:deploy')) {
      return { icon: 'refresh', label: t('overview.queue.retry'), run: run(item, async () => {
        for (const id of item.deliveries) await deployService.retryDelivery(id)
        done(t('overview.queue.redeployed', { name: item.label }), 'certificate')
      }) }
    }
    if (['revocation_unpublished', 'crl_due', 'crl_missing'].includes(item.kind) && item.can_publish !== false && hasPermission('write:crl')) {
      return { icon: 'send', label: t('overview.queue.publish'), run: run(item, async () => {
        await crlService.regenerate(item.id)
        done(t('notifications.crlRegenerated', { name: item.label }), 'ca')
      }, true) }
    }
    return null
  }
  const revocation = exposed && (
    <Suspense fallback={null}><RevokeExposed key={exposed.n} certificate={exposed.certificate} /></Suspense>
  )
  const renewal = renewing && (
    <Suspense fallback={null}>
      <IssueCertificateDialog open mode="renew" certificate={renewing} onOpenChange={() => setRenewing(null)}
        onRevoke={() => { setExposed((prev) => ({ certificate: renewing, n: (prev?.n || 0) + 1 })); setRenewing(null) }}
        onIssued={() => { window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'certificate' } })); reload() }}
        onOpen={(cert) => navigate(`/certificates?item=${cert.id}`)} />
    </Suspense>
  )
  return { actionOf, busy, renewal, revocation }
}

/** The row's deadline: a delay and the date, the countdown under it; a date that tells when it happened reads as « il y a ». */
function Due({ item }) {
  const { t } = useTranslation()
  const at = serverMs(item.due_at)
  if (!Number.isFinite(at) || UNDATED_KINDS.includes(item.kind)) return <QueueDue label="–" date="" tone="" />
  const since = SINCE_KINDS.includes(item.kind)
  const tone = since ? '' : dueTone(item.due_at)
  const share = since ? null : countdownShare(at)
  return (
    <QueueDue due={item.due_at} tone={tone}
      label={since ? compactAgo(item.due_at, t, { minutes: true }) : compactDue(item.due_at, t)} date={formatDate(item.due_at, { time: true })}>
      {share !== null && (
        <span className="countdown" data-tone={tone || 'neutral'} role="img"
          aria-label={t('overview.queue.countdown', { count: Math.ceil((at - Date.now()) / DAY_MS) })}>
          <i style={{ width: `${Math.max(3, Math.round(share * 100))}%` }} />
        </span>
      )}
    </QueueDue>
  )
}

function Row({ item, actions, hidden, acts }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const to = item.href_hint || null
  const group = GROUP_OF[item.kind]
  const critical = item.tier === 'critical'
  const kind = t(`overview.kind.${item.kind}`, { defaultValue: item.kind })
  // An approval is named as on its page: what is asked for, on what, and by whom
  const name = item.request ? requestTitle(item.request, t) : item.label || kind
  const action = actions.actionOf(item)
  const key = `${item.kind}-${item.id}`
  const cause = item.request ? requestedLine(item.request, t) : queueCause(item, t)
  const open = REVIEW_KINDS.includes(item.kind) && acts(item.kind)
    ? { icon: 'approve', label: t('overview.queue.review') }
    : item.kind === 'ca_expiring' ? { icon: 'shield', label: t('overview.queue.viewCa') } : { icon: 'right', label: t('overview.queue.open') }
  return (
    <li className="queue-row" data-row={key} data-type={TYPE_OF[group] || group} data-kind={item.kind} data-tier={item.tier}
      data-due={serverMs(item.due_at) || undefined} hidden={hidden}>
      <span className="queue-icon" aria-hidden="true"><Icon name={critical ? 'warning' : (GROUP_ICON[group] || 'clock')} /></span>
      <div className="queue-main">
        <p className="queue-head">
          {/* With an operation, the name keeps the way to the object; otherwise the action is that way */}
          {action && to
            ? <button type="button" className="text-link queue-subject" data-open={key} onClick={() => navigate(to)}>{name}</button>
            : <strong>{name}</strong>}
          {critical && <span className="sr-only">{t('overview.queue.critical')}</span>}
          {name !== kind && <span className="queue-kind">{kind}</span>}
        </p>
        {cause && <p className="queue-detail" title={cause}><span className="queue-cause">{cause}</span></p>}
      </div>
      <Due item={item} />
      <div className="queue-action">
        {action ? (
          <button type="button" className="btn" disabled={actions.busy !== null} onClick={action.run} data-write=""
            aria-label={`${action.label} ${name}`} aria-busy={actions.busy === key}>
            <Icon name={action.icon} />{action.label}
          </button>
        ) : item.kind === 'ca_expiring' && to ? (
          <Link to={to} className="btn" data-ca-link={item.id} aria-label={`${open.label} ${name}`}><Icon name={open.icon} />{open.label}</Link>
        ) : to && (
          <button type="button" className="btn" data-open={key} aria-label={`${open.label} ${name}`} onClick={() => navigate(to)}>
            <Icon name={open.icon} />{open.label}
          </button>
        )}
      </div>
    </li>
  )
}

export function QueueCard({ defaultOpen = false, onToggle }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const state = useCardData((o) => overviewService.getQueue(QUEUE_LIMIT, { reuse: o?.mount }), ['certificate', 'ca', 'truststore'], 'queue',
    () => overviewService.peekQueue(QUEUE_LIMIT))
  const actions = useRowActions(state.refresh)
  const acts = actsOn(usePermission())
  const watcher = onlyWatches(acts)
  const [open, setOpen] = useState(defaultOpen)
  const [watchOpen, setWatchOpen] = useState(false)
  const [group, setGroup] = useState('')
  // The saved preference may arrive after mounting: it wins over the initial state
  useEffect(() => { setOpen(defaultOpen) }, [defaultOpen])
  // A figure or another card asks for one type: kept by the page until this card is mounted and loaded
  const page = useContext(OverviewContext)
  const [ask, setAsk] = useState(null)
  useEffect(() => {
    const take = (e) => setAsk((prev) => page?.takeQueueAsk?.() || (e ? { group: e.detail?.group || '' } : prev))
    take()
    window.addEventListener('ucm:overview-queue', take)
    return () => window.removeEventListener('ucm:overview-queue', take)
  }, [page])
  const loading = state.status === 'loading'
  useEffect(() => {
    if (!ask) return
    setGroup(ask.group)
    if (loading) return
    setAsk(null)
    requestAnimationFrame(() => {
      document.getElementById('card-queue')?.scrollIntoView?.({ block: 'start' })
      document.getElementById('card-queue-title')?.focus({ preventScroll: true })
    })
  }, [ask, loading])

  const data = state.data || {}
  const items = Array.isArray(data.items) ? data.items : []
  const counts = data.counts && typeof data.counts === 'object' ? data.counts : {}
  const split = queueSplit(data, acts)
  const inGroup = (g, of) => QUEUE_GROUPS[g].reduce((sum, k) => sum + of(k), 0)
  const listed = (k) => Number(counts[k]) || 0
  // What the title counts: the rows to act on, or to watch for who only watches
  const groupTotal = (g) => inGroup(g, watcher ? listed : (k) => toAct(data, k, acts))
  // A type asked for stays chosen at 0 rows, said empty; only a wholly empty queue drops it
  const whole = typeof data.total === 'number' ? data.total : items.length
  const active = QUEUE_GROUPS[group] && whole > 0 ? group : ''
  const groups = Object.keys(QUEUE_GROUPS).filter((g) => groupTotal(g) > 0 || g === active)
  const loaded = active ? items.filter((i) => GROUP_OF[i.kind] === active) : items
  // The type chosen counts rows the whole queue's limit left out: they are asked for themselves
  const short = active && loaded.length < Math.min(QUEUE_LIMIT, inGroup(active, listed)) ? active : ''
  const [typed, setTyped] = useState(null)
  useEffect(() => {
    if (!short) return undefined
    let live = true
    const keep = (rows) => { if (live) setTyped((prev) => ({ group: short, items: rows ?? (prev?.group === short ? prev.items : null) })) }
    overviewService.getQueueOf(QUEUE_GROUPS[short], QUEUE_LIMIT).then((res) => keep(Array.isArray(res?.data?.items) ? res.data.items : null), () => keep(null))
    return () => { live = false }
  }, [short, state.data])
  const answered = !short || typed?.group === short
  const shown = (short && answered && typed.items) || loaded
  const act = watcher ? shown : shown.filter((i) => !isWatch(i, acts))
  const watch = watcher ? [] : shown.filter((i) => isWatch(i, acts))
  const capped = act.length > VISIBLE && !open
  // A chip that keeps only rows to watch unfolds them: folded, it would show nothing
  const forced = Boolean(active) && act.length === 0
  const watchShown = forced || watchOpen
  const expected = active ? inGroup(active, listed) : (typeof data.total === 'number' ? data.total : shown.length)
  const renewals = toAct(data, 'manual_renewal_due', acts)
  const renewalsHref = listHref(data.filter_hints?.manual_renewal_due)
  const groupName = (g) => t(`overview.queue.group.${g}`)

  const toggle = () => { setOpen(!open); onToggle?.(!open) }
  const chip = (id, label, n) => (
    <button key={id || 'all'} type="button" className="queue-chip" id={`queue-chip-${id || 'all'}`} data-queue-type={id}
      aria-pressed={active === id} onClick={() => setGroup(id)}>
      {label}<span className="counter">{num(n)}</span>
    </button>
  )
  const more = act.length > VISIBLE && (
    <div className="queue-more">
      <button type="button" className="btn queue-more-btn" id="queue-more" aria-expanded={!capped} aria-controls="queue-list" onClick={toggle}>
        <Icon name={capped ? 'down' : 'up'} />
        {capped ? t('overview.queue.unfold', { count: act.length - VISIBLE }) : t('overview.queue.less')}
      </button>
    </div>
  )
  const watchGroup = watch.length > 0 && (
    <>
      <div className="queue-group" id="queue-watch-group">
        <span className="queue-icon" aria-hidden="true"><Icon name="clock" /></span>
        <p className="queue-group-text" id="queue-watch-label">
          <strong>{t('overview.queue.watch', { count: watch.length })}</strong>
          <span className="queue-group-note">{t(watch.every((i) => acts(i.kind)) ? 'overview.queue.watchNote' : 'overview.queue.watchNoteOthers')}</span>
        </p>
        {!forced && (
          <button type="button" className="btn queue-watch-btn" id="queue-watch-toggle" aria-expanded={watchShown} aria-controls="queue-watch"
            aria-label={t(watchShown ? 'overview.queue.watchHide' : 'overview.queue.watchShow', { count: watch.length })}
            onClick={() => setWatchOpen(!watchOpen)}>
            <Icon name={watchShown ? 'up' : 'down'} />{watchShown ? t('overview.queue.hide') : t('overview.queue.show')}
          </button>
        )}
      </div>
      <ol className="queue-list queue-watch" id="queue-watch" aria-labelledby="queue-watch-label" hidden={!watchShown}>
        {watch.map((item) => <Row key={`${item.kind}-${item.id}`} item={item} actions={actions} acts={acts} />)}
      </ol>
    </>
  )
  const empty = state.status === 'ready' && shown.length === 0 && !short && (
    // A filter with no row is not an empty queue: no check mark
    <p className="queue-none" id="queue-empty">
      {!active && <Icon name="check" />}{active ? t('overview.queue.emptyType', { name: groupName(active) }) : t('overview.queue.none')}
      {active && <button type="button" className="text-link" data-queue-type="" onClick={() => setGroup('')}>{t('overview.queue.seeAll')}</button>}
    </p>
  )

  return (
    <>
    <OverviewCard id="queue" state={state} route="GET /api/v2/dashboard/queue" count={num(watcher ? data.total : split.act)}
      title={watcher ? t('overview.queue.watcherTitle') : undefined}
      tools={renewals > 0 && renewalsHref && (
        <button type="button" className="text-link" data-dashboard-link="renewal" onClick={() => navigate(renewalsHref)}>
          {t('overview.queue.toRenew', { count: renewals })} <Icon name="right" />
        </button>
      )}>
      {(groups.length > 1 || active) && (
        <div className="queue-filters" role="group" aria-label={t('overview.queue.filterLabel')}>
          {chip('', t('overview.queue.group.all'), watcher ? data.total : split.act)}
          {groups.map((g) => chip(g, groupName(g), groupTotal(g)))}
        </div>
      )}
      {empty || (
        <>
          {act.length > 0 && (
            <ol className="queue-list" id="queue-list" aria-label={t('overview.queue.listLabel')}>
              {act.map((item, n) => <Row key={`${item.kind}-${item.id}`} item={item} actions={actions} acts={acts} hidden={capped && n >= VISIBLE} />)}
            </ol>
          )}
          {act.length === 0 && !active && <p className="queue-none"><Icon name="check" />{t('overview.queue.none')}</p>}
          {more}
          {watchGroup}
        </>
      )}
      {answered && shown.length < expected && (
        <p className="queue-none" data-partial="">{t('overview.queue.partial', { shown: shown.length, total: expected })}</p>
      )}
    </OverviewCard>
    {actions.renewal}
    {actions.revocation}
    </>
  )
}
