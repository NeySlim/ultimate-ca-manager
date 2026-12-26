/**
 * The foot of the side menu: the background work running, each kind a way to its page, the detached windows, then
 * the cluster, and the service in one line: a dot and the version. Its state is in words there only when it is not
 * good; otherwise, and the node that answered, in the tip. The live connection shows when it is lost. Nothing is drawn for a field /health omits.
 */
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Icon } from '../atelier/Icon'
import { WebSocketIndicator } from '../WebSocketIndicator'
import { useToolbarMenu } from '../list/useToolbarMenu'
import { useDetached } from '../detached/useDetached'
import { KIND_ICONS } from '../detached/kindIcons'
import { usePanel } from './openPanel'
import { haState, useHealth } from './health'

// Where a running job is followed: backup and restore in Settings, the chain check in the journal,
// the reverse DNS resolution among the certificates found
const JOB_PAGES = { backup: '/settings?tab=backup', restore: '/settings?tab=backup', audit_verify: '/audit', discovery_dns: '/discovery?tab=discovered' }

/** The cluster in a few words: all current, nodes late, or maintenance. */
function haSummary(ha, t) {
  if (ha.maintenance) return ['warn', 'refresh', t('shell.haMaintenanceShort')]
  if (ha.stale > 0) return ['warn', 'warning', t('shell.haLate', { count: ha.stale })]
  if (ha.nodes !== null) return ['good', 'check', t('shell.haNodes', { count: ha.nodes })]
  return null
}

/** The detached windows, in a small menu: choosing one brings it in front with the focus. */
function DetachedMenu({ detached, t }) {
  // One of the shell's panels: opening it closes the others, and the reverse
  const [open, setOpen] = usePanel('status-windows')
  const { buttonRef, menuRef, onButtonKeyDown } = useToolbarMenu(open, setOpen)
  const { windows, front } = detached
  useEffect(() => { if (!windows.length) setOpen(false) }, [windows.length]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open) return undefined
    const away = (e) => { if (!menuRef.current?.contains(e.target) && !buttonRef.current?.contains(e.target)) setOpen(false) }
    document.addEventListener('pointerdown', away)
    return () => document.removeEventListener('pointerdown', away)
  }, [open, menuRef, buttonRef]) // eslint-disable-line react-hooks/exhaustive-deps
  const label = t('shell.activity.windows', { count: windows.length })
  return (
    <div className="pop-wrap detached-wrap">
      <button ref={buttonRef} type="button" className="side-link" id="detached-button" data-tip={label} aria-haspopup="menu" aria-expanded={open}
        aria-controls="detached-menu" onClick={() => setOpen(!open)} onKeyDown={onButtonKeyDown}>
        <Icon name="layers" /><span className="side-label">{label}</span>
      </button>
      <ul ref={menuRef} className="pop-menu detached-menu" id="detached-menu" role="menu" aria-label={t('shell.activity.windowsLabel')} hidden={!open}>
        {/* The front window first */}
        {windows.map((w, i) => [w, w.z ?? i]).sort((a, b) => b[1] - a[1]).map(([w]) => (
          <li key={w.key} role="none">
            <button type="button" role="menuitem" tabIndex={-1} className="pop-item" data-detached-front={w.key}
              onClick={() => { setOpen(false); front(w.key, { focus: true }) }}>
              <Icon name={KIND_ICONS[w.kind] || 'layers'} /><span className="pop-label">{w.title || t('common.loading')}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** onShowNodes: opens the node list; omitted (no read:settings), the cluster is plain text. */
export function MenuStatus({ jobs, onShowNodes, idPrefix }) {
  const { t } = useTranslation()
  const health = useHealth()
  const detached = useDetached()
  const own = idPrefix === 'side'

  let tone = 'muted'
  let text = ''
  if (health === false) { tone = 'bad'; text = t('shell.statusUnreachable') }
  else if (health) {
    tone = health.safe_mode ? 'warn' : 'good'
    text = health.safe_mode ? t('shell.statusSafeMode') : t('shell.statusRunning')
  }
  const version = health?.version && t('shell.version', { version: health.version })
  const ha = haState(health)
  const node = [ha?.node && t('shell.haNode', { node: ha.node }), ha?.leader === true && t('shell.haLeader'), ha?.leader === false && t('shell.haFollower')]
    .filter(Boolean).join(' · ')
  const tip = [text, version, node].filter(Boolean).join(' · ') || undefined
  const summary = ha && haSummary(ha, t)
  const cluster = summary && (() => {
    const [haTone, icon, label] = summary
    const inner = <><Icon name={icon} /><span className="side-label">{label}</span></>
    const props = { id: own ? 'ha-button' : undefined, className: `side-link ha-link ${haTone}`, 'data-tip': label }
    return onShowNodes
      ? <button type="button" {...props} data-action="nodes" aria-haspopup="dialog" aria-label={t('shell.haIndicatorLabel', { state: label })} onClick={onShowNodes}>{inner}</button>
      : <span {...props}>{inner}</span>
  })()

  return (
    <div className="side-status">
      {jobs.map((job) => {
        const label = t(`shell.activity.jobs.${JOB_PAGES[job.kind] ? job.kind : 'other'}`)
        return (
          <Link key={job.id} to={JOB_PAGES[job.kind] || '/'} className="side-link" data-job={job.kind} data-tip={label}>
            <Icon name="refresh" /><span className="side-label">{label}</span>
          </Link>
        )
      })}
      {own && detached?.available && detached.windows.length > 0 && <DetachedMenu detached={detached} t={t} />}
      {cluster}
      <div className="side-service" data-tip={tip} title={tip}>
        <p role="status">
          <i className={`dot ${tone}`} aria-hidden="true" /><span className={tone === 'good' ? 'sr-only' : 'side-label'}>{text}</span>
        </p>
        {version && <small className="side-label">{version}</small>}
        <WebSocketIndicator />
      </div>
    </div>
  )
}
