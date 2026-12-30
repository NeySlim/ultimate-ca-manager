/**
 * The discovery docks: an analysis is the mockup's simplePage() dock (Aperçu: Propriétés, Résumé)
 * with the product's runs of it; a found certificate and a run are the product's further views,
 * drawn in the same dock and sections.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ActionMenu, Btn, CodeValue, Dock, DockBody, Facts, Icon, Notice, Pill, RecordList, RecordRow, Section, TextLink } from '../../components/atelier'
import { useOpenEntity } from '../../hooks/useOpenEntity'
import { discoveryService } from '../../services'
import { formatDate } from '../../lib/utils'
import { extensionRows, hexOctets, isOctets } from '../../lib/certificateDetail'
import { digestHex } from '../../lib/digestHex'
import { keyAlgorithmLabel } from '../../lib/keyAlgorithms'
import { protocolLabel } from '../../lib/starttls'
import { PemPanel } from '../certificates/inspector/PemPanel'
import { CertificateSave } from '../tools/CertificateSave'
import { ChainRecords } from '../tools/ChainRecords'
import { RunHosts } from './RunHosts'
import { FOUND_TONES, RUN_TONES, SCAN_TONES, VALIDITY_TONES, foundValidity, dnParts, durationLabel, errorHint, foundState, portsOf, runState, targetsOf, runTitle, foundTitle, useScanFacts } from './discoveryModel'

const when = (d) => (d ? formatDate(d, { time: true }) : '—')
const mono = (v) => <span className="mono">{v}</span>
// A moment, or the absence in grey when there is none
const moment = (label, d) => (d ? [label, when(d)] : { label, absent: '—' })
// Key identifiers are digests: copied whole, in equal lines
const HEX_EXTENSIONS = new Set(['subject_key_identifier', 'authority_key_identifier'])

export function ScanPill({ state }) {
  const { t } = useTranslation()
  return <Pill label={t(`discovery.scans.state.${state}`)} tone={SCAN_TONES[state]} />
}
export function RunPill({ run }) {
  const { t } = useTranslation()
  const s = runState(run)
  return <Pill label={t(`discovery.runs.state.${s}`)} tone={RUN_TONES[s]} />
}
export function FoundPill({ cert }) {
  const { t } = useTranslation()
  const s = foundState(cert)
  // Held here, but its record carries another certificate by now: the endpoint still serves the old one
  if (cert.previous_version_of) return <Pill label={t('previousVersions.one')} tone="warn" />
  return <Pill label={t(`discovery.found.state.${s}`)} tone={FOUND_TONES[s]} />
}

/** The end of a found certificate, then what it means today; nothing more while it is valid for long. */
export function FoundEnd({ cert, time }) {
  const { t } = useTranslation()
  const validity = foundValidity(cert)
  if (!cert.not_after) return '—'
  const words = validity === 'expired' ? t('common.expired') : t('discovery.found.inDays', { count: cert.days_until_expiry })
  return <>{formatDate(cert.not_after, time ? { time: true } : undefined)}{validity !== 'valid' && validity && <> · <span className={VALIDITY_TONES[validity]}>{words}</span></>}</>
}

export function ScanDock({ profile, run, runs, state, section, onSection, onClose, onOpenRun, actions }) {
  const { t } = useTranslation()
  const facts = useScanFacts()
  const own = runs.filter((r) => r.scan_profile_id === profile.id)
  return (
    <Dock label={t('atelier.detailOf', { name: t('shell.moduleLabel.discovery') })} tabsLabel={t('atelier.openItem')} activeKey={profile.id}
      tabs={[{ key: profile.id, title: profile.name, icon: 'radar' }]} onClose={onClose}>
      <DockBody icon="radar" title={profile.name} badge={<ScanPill state={state} />} actions={actions}
        sections={[['overview', t('atelier.overview')], ['runs', t('discovery.scans.runsTab')]]}
        section={section} onSection={onSection} sectionsLabel={t('atelier.sectionsOf', { name: profile.name })}>
        {section === 'runs' ? (
          <RecordList empty={t('discovery.noHistory')}>
            {own.map((r) => (
              <RecordRow key={r.id} title={when(r.started_at)}
                meta={t('discovery.runs.summary', { count: r.certs_found ?? 0, targets: r.targets_scanned ?? 0 })} badge={<RunPill run={r} />}
                action={onOpenRun && <TextLink onClick={() => onOpenRun(r.id)}>{t('discovery.hosts.see')}</TextLink>} />
            ))}
          </RecordList>
        ) : (
          <div className="module-detail">
            <Section title={t('atelier.properties')}>
              <Facts items={[
                targetsOf(profile).length ? { label: t('discovery.form.range'), value: targetsOf(profile).join(', '), long: true } : { label: t('discovery.form.range'), absent: '—' },
                // Never run: the finding is a missing value, in the grey of the other absent facts
                run ? [t('discovery.scans.found'), facts.found(profile, run)] : { label: t('discovery.scans.found'), absent: t('discovery.scans.notScanned') },
                [t('discovery.scans.last'), facts.last(profile, run)],
                { label: t('atelier.state'), state: [SCAN_TONES[state], t(`discovery.scans.state.${state}`)] },
                [t('discovery.ports'), portsOf(profile).join(', ')],
                [t('common.protocol'), protocolLabel(profile.protocol, t)],
                [t('discovery.schedule'), facts.schedule(profile)],
                profile.schedule_enabled && profile.next_scan_at && [t('discovery.scans.next'), when(profile.next_scan_at)],
                profile.notify_email && [t('discovery.notifyEmail'), profile.notify_email],
              ]} />
            </Section>
            <Section title={t('atelier.summary')}>
              <p className="summary">{profile.description || <span className="muted">{t('discovery.scans.noDescription')}</span>}</p>
            </Section>
          </div>
        )}
      </DockBody>
    </Dock>
  )
}

export function RunDock({ run, section, onSection, onClose, onOpenFound }) {
  const { t } = useTranslation()
  const title = runTitle(run, t)
  return (
    <Dock label={t('atelier.detailOf', { name: t('shell.moduleLabel.discovery') })} tabsLabel={t('atelier.openItem')} activeKey={run.id}
      tabs={[{ key: run.id, title, icon: 'clock' }]} onClose={onClose}>
      <DockBody icon="clock" title={title} badge={<RunPill run={run} />}
        sections={[['hosts', t('discovery.hosts.tab')], ['overview', t('atelier.overview')]]}
        section={section} onSection={onSection} sectionsLabel={t('atelier.sectionsOf', { name: title })}>
        {section === 'hosts' ? <RunHosts key={run.id} run={run} onOpenFound={onOpenFound} /> : <div className="module-detail">
          <Section title={t('atelier.properties')}>
            <Facts items={[
              [t('discovery.profile'), title],
              [t('discovery.certsFound'), run.certs_found ?? 0],
              run.new_certs > 0 && [t('discovery.runs.new'), run.new_certs],
              run.changed_certs > 0 && [t('discovery.runs.changed'), run.changed_certs],
              [t('discovery.targetsScanned'), `${run.targets_scanned ?? 0} / ${run.total_targets ?? '—'}`],
              moment(t('discovery.startedAt'), run.started_at),
              moment(t('discovery.completedAt'), run.completed_at),
              durationLabel(run.duration_seconds) ? [t('discovery.duration'), durationLabel(run.duration_seconds)] : { label: t('discovery.duration'), absent: '—' },
              run.triggered_by && [t('discovery.runs.trigger'), [t(`discovery.runs.by.${run.triggered_by}`, { defaultValue: run.triggered_by }), run.triggered_by_user].filter(Boolean).join(' · ')],
              { label: t('atelier.state'), state: [RUN_TONES[runState(run)], t(`discovery.runs.state.${runState(run)}`)] },
            ]} />
          </Section>
        </div>}
      </DockBody>
    </Dock>
  )
}

const FOUND_SECTIONS = { overview: 'atelier.overview', chain: 'inspector.sections.chain', pem: 'inspector.sections.pem', save: 'discovery.found.saveTab' }

export function FoundDock({ cert, section = 'overview', onSection, onClose, onImported, actions }) {
  const { t } = useTranslation()
  const openEntity = useOpenEntity()
  const [detail, setDetail] = useState(null)
  const failed = cert.status === 'error'
  useEffect(() => {
    if (!cert?.id || failed) return undefined
    let live = true
    discoveryService.getById(cert.id).then((res) => { if (live) setDetail(res?.data || res) }).catch(() => {})
    return () => { live = false }
  }, [cert?.id, cert?.last_seen, cert?.status, cert?.ucm_certificate_id, failed])
  const c = { ...cert, ...(detail || {}) }
  const title = foundTitle(cert, t)
  const hint = errorHint(cert.scan_error)
  const dn = (v) => {
    const parts = dnParts(v)
    return parts.length ? <Facts items={parts.map(([k, val], i) => [`${k}${parts.slice(0, i).some(([x]) => x === k) ? ` (${i})` : ''}`, val])} /> : <p className="muted small">—</p>
  }
  const exts = extensionRows(c.extensions, null, t)
  // What the scan kept of the handshake, in the shape of the SSL Checker's answer; none for a failure
  const seen = c.inspection
  const sections = seen ? Object.keys(FOUND_SECTIONS) : ['overview']
  const shown = sections.includes(section) ? section : 'overview'
  return (
    <Dock label={t('atelier.detailOf', { name: t('shell.moduleLabel.discovery') })} tabsLabel={t('atelier.openItem')} activeKey={cert.id}
      tabs={[{ key: cert.id, title, icon: 'cert' }]} onClose={onClose}>
      <DockBody icon="cert" title={title} badge={<FoundPill cert={cert} />} actions={actions}
        sections={sections.map((s) => [s, t(FOUND_SECTIONS[s])])} section={shown} onSection={onSection} sectionsLabel={t('atelier.sectionsOf', { name: title })}>
        {shown === 'chain' && (
          <div className="module-detail">
            {!seen.handshake_kept && <Notice>{t('discovery.found.handshakeNotKept')}</Notice>}
            <Section title={t('tools.presentedChain')}>
              <p className="muted small">{t('tools.presentedChainHint')}</p>
              <ChainRecords list={seen.chain} label={t('tools.presentedChain')} />
            </Section>
          </div>
        )}
        {shown === 'pem' && <PemPanel cert={seen} />}
        {shown === 'save' && (
          <CertificateSave key={cert.id} id="found-save" leaf={seen.chain[0]} chain={seen.chain.slice(1)} offerChain={seen.chain.length > 1}
            fileBase={cert.sni_hostname || cert.target} onImported={onImported} />
        )}
        {shown === 'overview' && <div className="module-detail">
          {seen?.issues?.length > 0 && <Notice tone="warn">{seen.issues.join(' · ')}</Notice>}
          {failed && (
            <div className="notice bad" role="note"><Icon name="warning" /><span><span className="mono">{cert.scan_error}</span>{hint && <><br />{t(hint)}</>}</span></div>
          )}
          <Section title={t('atelier.properties')}>
            <Facts items={[
              { label: t('discovery.host'), value: `${cert.target}:${cert.port || 443}`, kind: 'url' },
              [t('common.protocol'), protocolLabel(cert.protocol || 'tls', t)],
              cert.sni_hostname && ['SNI', mono(cert.sni_hostname)],
              cert.dns_hostname ? [t('discovery.reverseDnsName'), cert.dns_hostname] : { label: t('discovery.reverseDnsName'), absent: '—' },
              { label: t(failed ? 'atelier.state' : 'discovery.found.inventory'), state: [FOUND_TONES[foundState(cert)], t(`discovery.found.state.${foundState(cert)}`)],
                action: cert.ucm_certificate_id
                  ? <button type="button" className="text-link" onClick={() => openEntity('certificate', cert.ucm_certificate_id)}>#{cert.ucm_certificate_id}</button>
                  : c.ucm_ca_id && <button type="button" className="text-link" onClick={() => openEntity('ca', c.ucm_ca_id)}>{t('discovery.found.heldAsCa')}</button> },
              cert.previous_version_of && { label: t('previousVersions.one'), long: true,
                value: t('previousVersions.of', { name: cert.previous_version_of.name, date: formatDate(cert.previous_version_of.replaced_at) }) },
              !failed && (cert.serial_number
                ? { label: t('common.serialNumber'), value: hexOctets(cert.serial_number), kind: 'hex', long: hexOctets(cert.serial_number).length > 23 }
                : { label: t('common.serialNumber'), absent: '—' }),
              !failed && moment(t('common.notBefore'), cert.not_before),
              !failed && [t('common.notAfter'), <FoundEnd key="end" cert={cert} time />],
              c.key_algorithm && [t('common.keyAlgorithm'), `${keyAlgorithmLabel(c.key_algorithm, t, c.security_level)}${c.key_size ? ` ${c.key_size}` : ''}${c.curve ? ` (${c.curve})` : ''}`],
              c.signature_algorithm && [t('common.issuerSignatureAlgorithm'), c.signature_algorithm],
              seen && (seen.tls_version ? [t('tools.tlsVersion'), seen.tls_version] : { label: t('tools.tlsVersion'), absent: t('discovery.found.nextScan') }),
              seen?.cipher?.name && [t('tools.cipher'), mono(seen.cipher.name)],
              moment(t('discovery.firstSeen'), cert.first_seen),
              moment(t('discovery.lastSeen'), cert.last_seen),
              cert.last_changed_at && [t('discovery.lastChanged'), when(cert.last_changed_at)],
            ]} />
          </Section>
          {!failed && <Section title={t('common.subject')}>{dn(cert.subject)}</Section>}
          {!failed && <Section title={t('common.issuer')}>{dn(cert.issuer)}</Section>}
          {!failed && (exts.length > 0 || cert.san_dns_names?.length > 0 || cert.san_ip_addresses?.length > 0) && (
            <Section title={t('discovery.found.extensions')}>
              <Facts items={exts.length ? exts.map((r) => ({
                // A key identifier takes the whole width, its octets on lines of their own
                key: r.key, label: r.label, long: !HEX_EXTENSIONS.has(r.key), wide: HEX_EXTENSIONS.has(r.key),
                value: HEX_EXTENSIONS.has(r.key)
                  ? r.values.map((v, i) => <div key={i}>{isOctets(digestHex(v)) ? <CodeValue value={digestHex(v)} kind="hex" label={r.label} /> : v}</div>)
                  : <>{r.values.map((v, i) => <span key={i}>{i > 0 && <br />}{v}</span>)}</>,
                sub: <span className="mono">{r.oid}{r.critical ? ` · ${t('inspector.cert.critical')}` : ''}</span>,
              }))
                : [{ label: t('discovery.subjectAltNames'), value: [...(cert.san_dns_names || []), ...(cert.san_ip_addresses || [])].join(', '), long: true }]} />
            </Section>
          )}
          {!failed && (c.fingerprint_sha256 || c.fingerprint_sha1) && (
            <Section title={t('common.fingerprint')}>
              <Facts items={[
                c.fingerprint_sha256 && { label: 'SHA-256', value: digestHex(c.fingerprint_sha256), kind: 'hex', long: true },
                c.fingerprint_sha1 && { label: 'SHA-1', value: digestHex(c.fingerprint_sha1), kind: 'hex', long: true },
              ]} />
            </Section>
          )}
        </div>}
      </DockBody>
    </Dock>
  )
}

/** The dock heading's actions on a found certificate. */
export function FoundActions({ cert, canScan, canRemove, busy, resolving, onRetry, onResolve, onRemove }) {
  const { t } = useTranslation()
  return (
    <>
      {cert.status === 'error' && canScan && (
        <Btn icon="refresh" id="found-retry" write disabled={busy || undefined} onClick={() => onRetry(cert)}>{t('discovery.retry')}</Btn>
      )}
      {canScan && onResolve && (
        <Btn icon="globe" id="found-resolve" write disabled={resolving || undefined} onClick={() => onResolve(cert)}>{t('discovery.dns.resolveOne')}</Btn>
      )}
      <ActionMenu label={t('inspector.moreActions', { name: foundTitle(cert, t) })} name={foundTitle(cert, t)}
        items={[canRemove && { id: 'delete', icon: 'trash', label: `${t('common.delete')}…`, danger: true, write: true, onClick: () => onRemove(cert) }]} />
    </>
  )
}
