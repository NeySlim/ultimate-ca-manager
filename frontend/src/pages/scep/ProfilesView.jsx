/**
 * The SCEP profiles, each an address of its own with its CA, template and challenge; the default address of
 * the settings stands among them, with the challenge of its CA.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Btn, FilterChips, Icon, ListView, NoMatch, Pill, Toolbar, useClientList, useSortParam } from '../../components/atelier'
import { useDockId } from '../../components/atelier/useDockParam'
import { useNotification } from '../../contexts'
import { useClipboard } from '../../hooks'
import { askDeletion } from '../../lib/confirmDeletion'
import { scepService } from '../../services'
import { SlotDock } from '../protocols/dockSlot'
import { useServiceActions } from '../protocols/useServiceActions'
import { DefaultProfileDock, ProfileDock } from './ProfileDock'

const BY_NAME = { key: 'name', asc: true }
const SORT_KEYS = ['name', 'ca', 'template', 'intune', 'state']
const TESTS = { '': () => true, active: (p) => p.enabled, disabled: (p) => !p.enabled, intune: (p) => p.intune_enabled }

export default function ProfilesView({ data, rows, empty, error, onEdit, onValues, onSettings }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showConfirm } = useNotification()
  const { copy } = useClipboard()
  const { loading, reload, setProfile } = data
  const { run } = useServiceActions(reload)
  const { openId, setOpenId } = useDockId()
  const [state, setState] = useState('')
  const [busy, setBusy] = useState(false)
  // The profile whose challenge is asked anew, then its new value, shown once
  const [rotate, setRotate] = useState(null)
  const [secret, setSecret] = useState(null)
  const list = useClientList(rows.filter(TESTS[state]), {
    resetKey: state, sortParam: useSortParam(BY_NAME, SORT_KEYS),
    sorts: {
      name: (p) => p.name, ca: (p) => p.ca_name || p.ca_refid, template: (p) => p.template_name || null,
      intune: (p) => (p.intune_enabled ? 0 : 1), state: (p) => (p.enabled ? 0 : 1),
    },
  })
  // An active profile the server refuses every new enrollment for (auto-approval without a challenge)
  const pill = (p) => (p.enabled && p.enrollment_blocked
    ? <Pill label={t('scep.enrollmentRefused')} tone="bad" />
    : <Pill label={t(p.enabled ? 'common.active' : 'common.disabled')} tone={p.enabled ? 'good' : 'muted'} />)
  const opened = rows.find((p) => p.id === openId)
  const close = () => setOpenId(null)
  const holding = (work) => async () => { setBusy(true); try { await work() } finally { setBusy(false) } }

  const actions = opened && {
    onToggle: holding(async () => {
      try {
        await scepService.updateProfile(opened.id, { enabled: !opened.enabled })
        showSuccess(t(opened.enabled ? 'scep.profileDisabled' : 'scep.profileEnabled', { name: opened.name }))
        setProfile(opened.id, { enabled: !opened.enabled })
        requestAnimationFrame(() => document.getElementById('scep-toggle')?.focus())
      } catch (e) {
        showError(e.message || t('common.saveFailed'))
      }
    }),
    onRotate: () => setRotate(opened),
    onEdit: () => onEdit(opened),
    onValues: () => onValues(opened.id),
    // A new RA certificate now; the former one keeps decrypting until it expires, so no client breaks
    onRenewRa: holding(() => run(() => scepService.rotateProfileRa(opened.id), 'scep.raRenewed', 'common.saveFailed')),
    onDelete: async () => {
      if (!await askDeletion(showConfirm, t, 'scepProfile', opened.name)) return
      if (await run(() => scepService.deleteProfile(opened.id), 'scep.profileDeleted', 'messages.errors.deleteFailed.generic')) close()
    },
  }
  // The old challenge stops working at once; the new value is shown once, whatever the clipboard does
  const confirmRotate = holding(async () => {
    const res = await run(() => scepService.regenerateProfileChallenge(rotate.id), null, 'common.saveFailed')
    if (!res) return
    const value = res.data?.challenge || res.challenge
    if (value) setSecret({ name: rotate.name, value })
    setRotate(null)
  })
  const chips = [['', t('common.all')], ['active', t('scep.filters.active')], ['disabled', t('scep.filters.disabled')], ['intune', 'Intune']]
    .map(([id, label]) => ({ id, label, count: rows.filter(TESTS[id]).length }))

  return (
    <>
      <ListView label="SCEP" caption={t('scep.caption')} icon="globe" list={list} nameSort="name" loading={loading} blank={!loading && !error && !rows.length}
        toolbar={rows.length > 1 && <Toolbar><FilterChips views={chips} active={state} onChange={setState} label={t('scep.filterByState')} /></Toolbar>}
        title={(p) => p.name} status={pill} openedId={openId} onOpen={(p) => setOpenId(p.id)}
        columns={[
          { id: 'ca', label: t('scep.columns.ca'), cell: (p) => p.ca_name || p.ca_refid || '—', kind: 'text', priority: 2, sort: 'ca' },
          { id: 'template', label: t('scep.columns.template'), cell: (p) => p.template_name || t('scep.noTemplate'), kind: 'text', priority: 3, sort: 'template' },
          { id: 'intune', label: 'Intune', cell: (p) => t(p.intune_enabled ? 'common.yes' : 'common.no'), kind: 'fit', priority: 3, labelled: true, sort: 'intune' },
          { status: true, sort: 'state' },
        ]}
        error={error}
        empty={rows.length
          ? <NoMatch title={t('table.noResults')} text={t('table.adjustFilters')} resetLabel={t('table.clearFilters')} onReset={() => setState('')} />
          : empty}
        footer={{ range: t('scep.range', list.counts(rows.length)) }} />
      <SlotDock>
        {opened && (opened.isDefault
          ? <DefaultProfileDock profile={opened} badge={pill(opened)} onClose={close} onSettings={onSettings} onChanged={reload} />
          : <ProfileDock profile={opened} badge={pill(opened)} busy={busy} actions={actions} onClose={close} />)}
      </SlotDock>
      {rotate && (
        <AtelierDialog size="narrow" title={t('scep.rotateTitle')} onClose={() => setRotate(null)} returnTo="scep-rotate">
          <div className="notice warn"><Icon name="warning" /><span>{t('scep.rotateWarning', { name: rotate.name })}</span></div>
          <div className="modal-actions">
            <Btn onClick={() => setRotate(null)}>{t('common.cancel')}</Btn>
            <Btn tone="primary" icon="refresh" id="scep-rotate-confirm" disabled={busy || undefined} onClick={confirmRotate}>{t('scep.regenerate')}</Btn>
          </div>
        </AtelierDialog>
      )}
      {secret && (
        <AtelierDialog size="narrow" title={t('scep.newChallengeTitle')} onClose={() => setSecret(null)} returnTo="scep-rotate">
          <p className="event-detail">{t('scep.newChallengeOnce', { name: secret.name })}{' '}<strong className="mono secret" id="scep-new-secret">{secret.value}</strong></p>
          <p className="small muted">{t('scep.newChallengeHint')}</p>
          <div className="modal-actions">
            <Btn icon="copy" id="scep-secret-copy" onClick={async () => { if (await copy(secret.value)) showSuccess(t('common.copied')) }}>{t('common.copy')}</Btn>
            <Btn tone="primary" write={false} onClick={() => setSecret(null)}>{t('common.close')}</Btn>
          </div>
        </AtelierDialog>
      )}
    </>
  )
}
