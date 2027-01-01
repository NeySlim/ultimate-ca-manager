/** The signing profiles: which may sign now and why one cannot, then the panel of the one open. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EmptyBlock, ListView, Pill, useClientList, useSortParam } from '../../components/atelier'
import { useDockId } from '../../components/atelier/useDockParam'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { useInFlight } from '../../hooks/useInFlight'
import { askDeletion } from '../../lib/confirmDeletion'
import { certificateName, profileState } from '../../lib/codeSigning'
import { accountService, codeSigningService, usersService } from '../../services'
import { dateOf } from '../admin/adminDates'
import { SlotDock } from '../protocols/dockSlot'
import { useServiceActions } from '../protocols/useServiceActions'
import FirstSteps from './FirstSteps'
import { NewKeyDialog } from './NewKeyDialog'
import { ProfileDock } from './ProfileDock'

const BY_NAME = { key: 'name', asc: true }
const SORT_KEYS = ['name', 'certificate', 'expires', 'signed', 'keys', 'state']
const TONES = { active: 'good', disabled: 'muted', blocked: 'bad' }
const LABELS = { active: 'common.active', disabled: 'common.disabled', blocked: 'codeSigning.cannotSign' }
const RANK = { blocked: 0, active: 1, disabled: 2 }

/** Revokes a key of the caller, or of the colleague who created it. */
async function revokeKey(key, username) {
  if (key.owner === username) return accountService.deleteApiKey(key.id)
  const { data } = await usersService.getAll({ search: key.owner, per_page: 100 })
  const owner = (data || []).find((u) => u.username === key.owner)
  return owner ? usersService.deleteApiKey(owner.id, key.id) : Promise.reject(new Error())
}

export default function ProfilesView({ profiles, loading, error, writable, onReload, onCreate, onEdit }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showConfirm } = useNotification()
  const { username } = usePermission()
  const { openId, setOpenId } = useDockId()
  const { run, confirmed } = useServiceActions(onReload)
  const [busy, hold] = useInFlight()
  const [keyFor, setKeyFor] = useState(null)
  const state = (p) => profileState(p, t)
  const expiry = (p) => p.certificate?.valid_to
  const signed = (p) => t('codeSigning.quotaUse', { count: p.signed_last_hour, quota: p.hourly_quota })
  const usable = (p) => p.keys.filter((k) => k.usable).length
  const list = useClientList(profiles, {
    sortParam: useSortParam(BY_NAME, SORT_KEYS),
    sorts: {
      name: (p) => p.name, certificate: certificateName, expires: (p) => expiry(p) && Date.parse(expiry(p)),
      signed: (p) => p.signed_last_hour, keys: usable, state: (p) => RANK[state(p).state],
    },
  })
  const pill = (p) => { const { state: s } = state(p); return <Pill tone={TONES[s]} label={t(LABELS[s])} /> }
  const opened = profiles.find((p) => p.id === openId)

  const actions = opened && writable && {
    onNewKey: () => setKeyFor(opened),
    onEdit: () => onEdit(opened),
    // One gesture, without a question: it is the emergency stop
    onToggle: () => hold(() => run(() => codeSigningService.updateProfile(opened.id, { enabled: !opened.enabled }),
      [opened.enabled ? 'codeSigning.disabledDone' : 'codeSigning.enabledDone', { name: opened.name }], 'common.saveFailed')),
    onRevokeKey: async (key) => {
      if (!await confirmed(t('codeSigning.revokeKeyText'), t('codeSigning.revokeKeyTitle', { name: key.name }), t('common.revoke'))) return
      await run(() => revokeKey(key, username), ['codeSigning.keyRevoked', { name: key.name }], 'codeSigning.keyRevokeFailed')
    },
    onDelete: async () => {
      if (!await askDeletion(showConfirm, t, 'codeSigningProfile', opened.name)) return
      if (await run(() => codeSigningService.deleteProfile(opened.id), 'codeSigning.deleted', 'messages.errors.deleteFailed.generic')) setOpenId(null)
    },
  }

  const blank = !loading && !error && !profiles.length
  return (
    <>
      {blank && writable ? <FirstSteps onCreate={onCreate} /> : (
        <ListView label={t('codeSigning.profiles')} caption={t('codeSigning.caption')} icon="code" list={list} nameSort="name" loading={loading} blank={blank} error={error}
          title={(p) => p.name} status={pill} openedId={openId} onOpen={(p) => setOpenId(p.id)}
          nameExtra={(p) => { const { state: s, why } = state(p); return s === 'blocked' ? <span className="rl-meta row-why">{why}</span> : null }}
          columns={[
            { id: 'certificate', label: t('common.certificate'), cell: certificateName, title: certificateName, kind: 'text', priority: 3, sort: 'certificate' },
            { id: 'expires', label: t('common.expires'), labelFull: t('table.fullExpires'), cell: (p) => dateOf(expiry(p), locale) || '—', kind: 'fit', priority: 2, labelled: true, sort: 'expires' },
            { id: 'signed', label: t('codeSigning.lastHour'), cell: signed, kind: 'fit', priority: 3, labelled: true, sort: 'signed' },
            { id: 'keys', label: t('codeSigning.keysCount'), cell: usable, kind: 'fit', priority: 3, labelled: true, sort: 'keys' },
            { status: true, sort: 'state' },
          ]}
          empty={<EmptyBlock id="code-signing" icon="code" title={t('codeSigning.empty')} text={t('codeSigning.steps.intro')} />}
          footer={{ range: t('codeSigning.range', list.counts(profiles.length)) }} />
      )}
      <SlotDock>{opened && <ProfileDock profile={opened} badge={pill(opened)} why={state(opened).why} actions={actions} busy={busy} onClose={() => setOpenId(null)} />}</SlotDock>
      {keyFor && <NewKeyDialog profile={keyFor} onCreated={onReload} onClose={() => setKeyFor(null)} />}
    </>
  )
}
