/**
 * A small server behind the PKI setup assistant's tests: the protocol address, the CAs with their
 * pointers, an intermediate's certificate copying its parent's pointers at its creation (as
 * ca_creation does), and every call recorded in order. Mocks stay in each test file (hoisted).
 */
import { vi, expect } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

export const P = 'cas.pkiWizard.'
export const BASE = 'http://pki.example'
export const ALL_PERMS = ['write:cas', 'read:settings', 'write:settings', 'admin:settings', 'write:crl']

export const endpoints = (base = BASE, effective = base, port = 8080) => ({
  protocol: { base_url: base, effective_url: effective, http_protocol_port: port },
})

const urlsOf = (rec) => ({
  cdp_url: rec.cdp_enabled ? `${BASE}/cdp/ca${rec.id}.crl` : '', cdp_urls: rec.cdp_enabled ? [`${BASE}/cdp/ca${rec.id}.crl`] : [],
  ocsp_url: rec.ocsp_enabled ? `${BASE}/ocsp` : '', ocsp_urls: rec.ocsp_enabled ? [`${BASE}/ocsp`] : [],
  aia_ca_issuers_url: rec.aia_ca_issuers_enabled ? `${BASE}/ca/ca${rec.id}.cer` : '',
  aia_ca_issuers_urls: rec.aia_ca_issuers_enabled ? [`${BASE}/ca/ca${rec.id}.cer`] : [],
})

/** A CA record as GET /cas lists it; `pointers` names those already on. */
export function caRecord({ id, root = true, parent = null, name, pointers = [], ...over }) {
  const rec = {
    id, is_root: root, parent_id: parent, status: 'Active', has_private_key: true, name: name || `CA ${id}`,
    common_name: name || `CA ${id}`, organization: 'Acme', country: 'FR', key_type: 'RSA 3072',
    created_at: `2026-0${Math.min(9, id)}-01T00:00:00Z`, valid_to: '2046-01-01T00:00:00Z',
    cdp_enabled: pointers.includes('cdp'), ocsp_enabled: pointers.includes('ocsp'), aia_ca_issuers_enabled: pointers.includes('aia'),
    ...over,
  }
  return { ...rec, ...urlsOf(rec), ...over }
}

const refusal = (status, message) => Object.assign(new Error(message), { status, data: {} })

export function serve(api, { cas = [], address = endpoints(), policy = {}, profiles = [], defaultProfile = '' } = {}) {
  const state = {
    calls: [], address, policy, profiles, defaultProfile, nextId: 100,
    cas: new Map(cas.map((c) => [c.id, c])), ext: {}, crl: {},
    patchFailures: 0, refuseAddress: null, effectiveAfterPatch: undefined, failCrl: [], onRead: null,
  }
  const record = (name, impl) => async (...args) => { state.calls.push([name, ...args]); return impl(...args) }
  const pointersOf = (rec) => ({
    crl_distribution_points: { urls: rec.cdp_enabled ? rec.cdp_urls : [] },
    authority_info_access: { ocsp: rec.ocsp_enabled ? rec.ocsp_urls : [], ca_issuers: rec.aia_ca_issuers_enabled ? rec.aia_ca_issuers_urls : [] },
  })
  Object.keys(api).forEach((k) => delete api[k])
  Object.assign(api, {
    settings: {
      getPublicEndpoints: record('getPublicEndpoints', () => ({ data: state.address })),
      updateBulk: record('updateBulk', (body) => {
        if (state.refuseAddress) throw refusal(400, state.refuseAddress)
        const effective = state.effectiveAfterPatch !== undefined ? state.effectiveAfterPatch : body.protocol_base_url
        state.address = endpoints(body.protocol_base_url, effective, state.address?.protocol?.http_protocol_port ?? 8080)
        return { data: {} }
      }),
      preflightPublicEndpoints: record('preflight', () => ({ data: { checks: [
        { label: 'admin', host: 'admin.example', dns: 'ok', tls: 'ok', detail: '' },
        { label: 'protocol', host: 'pki.example', dns: 'ok', tls: 'fail', detail: 'HTTP :80: refused' },
      ] } })),
      getAll: async () => ({ data: { compliance_profile_default: state.defaultProfile } }),
    },
    policies: { getEffective: async () => ({ data: state.policy }) },
    system: { getComplianceProfiles: async () => ({ data: state.profiles }) },
    cas: {
      create: record('create', (body) => {
        const id = state.nextId++
        const parent = body.parentCAId != null ? state.cas.get(Number(body.parentCAId)) : null
        const rec = caRecord({
          id, root: body.type === 'root', parent: parent?.id ?? null, name: body.commonName, organization: body.organization,
          country: body.country, created_at: '2026-12-01T00:00:00Z', compliance_profile: body.complianceProfile || null,
          pointers: ['cdp'],
        })
        state.cas.set(id, rec)
        // The certificate copies the parent's pointers once, at its signature
        if (parent) state.ext[id] = pointersOf(parent)
        return { data: rec }
      }),
      update: record('update', (id, body) => {
        if (state.patchFailures > 0) { state.patchFailures -= 1; throw refusal(400, 'Cannot auto-generate OCSP URL') }
        const cur = state.cas.get(Number(id))
        const next = { ...cur, ...body }
        const rec = { ...next, ...urlsOf(next) }
        state.cas.set(Number(id), rec)
        return { data: rec }
      }),
      getById: record('getById', (id) => {
        state.onRead?.(Number(id), state)
        const rec = state.cas.get(Number(id))
        return { data: { ...rec, extensions: state.ext[rec.id] || pointersOf({}), crlStatus: state.crl[rec.id] || 'Not Generated', nextCrlUpdate: 'N/A' } }
      }),
    },
    crl: {
      regenerate: record('regenerate', (id) => {
        if (state.failCrl.includes(Number(id))) throw refusal(409, 'CRL busy')
        state.crl[Number(id)] = 'Active'
        return { data: {} }
      }),
    },
  })
  return state
}

/** The assistant mounted as the page mounts it, its handlers recorded. */
export function mount(Wizard, state, props = {}) {
  const handlers = { onResume: vi.fn(), onClose: vi.fn(), onFinish: vi.fn(), onOpenFull: vi.fn(), onOpenImport: vi.fn() }
  const view = render(<MemoryRouter><div className="atl"><Wizard cas={[...state.cas.values()]} {...handlers} {...props} /></div></MemoryRouter>)
  return { ...view, ...handlers }
}

export const next = () => fireEvent.click(screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ }))
export const nextButton = () => screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ })
export const title = () => document.getElementById('pki-wizard-step-title').textContent
export const atStep = (key) => waitFor(() => expect(title()).toBe(`${P}${key}`))
export const names = (state) => state.calls.map((c) => c[0])
export const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
export const loaded = () => waitFor(() => expect(screen.queryByText(`${P}addressCurrent`) || screen.queryByTestId('pki-wizard-address-missing')).toBeTruthy())
