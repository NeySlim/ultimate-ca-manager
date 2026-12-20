/**
 * allowedCaKeys answers what the full creation form offers on the same policies: the form is mounted
 * and its key families and sizes compared, so the assistant and the form cannot drift apart.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ getEffective: vi.fn(), getProviders: vi.fn(), getProfiles: vi.fn(), getAll: vi.fn() }))

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../../services', () => ({
  casService: { create: vi.fn() },
  hsmService: { getProviders: mocks.getProviders, getSigningKeys: vi.fn() },
  policiesService: { getEffective: mocks.getEffective },
  systemService: { getComplianceProfiles: mocks.getProfiles },
  settingsService: { getAll: mocks.getAll },
}))
vi.mock('../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }) }))
vi.mock('../../hooks', () => ({ useWebSocket: () => ({ muteToasts: vi.fn() }) }))

import { CreateCAModal } from '../../pages/cas/CreateCAModal'
import { allowedCaKeys } from '../caKeyChoices'

const values = (label) => within(screen.getByLabelText(label)).getAllByRole('option').map((o) => o.value)

// What the form offers: each family, then its sizes
async function formKeys() {
  const out = []
  for (const algo of values('common.keyAlgorithm')) {
    fireEvent.change(screen.getByLabelText('common.keyAlgorithm'), { target: { value: algo } })
    await waitFor(() => expect(screen.getByLabelText('common.keyAlgorithm')).toHaveValue(algo))
    for (const size of values('common.keySize')) out.push([algo, size])
  }
  return out
}

const CASES = {
  open: { data: { allowed_key_types: null } },
  fips: { data: { allowed_key_types: null, fips: true } },
  fipsModule: { data: { allowed_key_types: null, fips: true, fips_key_types: ['RSA-3072', 'RSA-4096', 'EC-P384', 'ML-DSA-65'] } },
  noMldsa: { data: { allowed_key_types: null, ml_dsa: false } },
  pqStandalone: { data: { allowed_key_types: null, pq_standalone: true } },
  listed: { data: { allowed_key_types: ['RSA-4096', 'EC-P384', 'ED25519'] } },
}
const limits = (d) => ({
  allowedKeyTypes: d.allowed_key_types ?? null, fips: d.fips === true, fipsKeys: d.fips_key_types ?? null,
  mldsa: d.ml_dsa !== false, pqStandalone: d.pq_standalone === true,
})

describe('allowedCaKeys equals the full form', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getProviders.mockResolvedValue({ data: [] })
    mocks.getProfiles.mockResolvedValue({ data: [] })
    mocks.getAll.mockResolvedValue({ data: {} })
  })

  for (const [name, effective] of Object.entries(CASES)) {
    it(`on ${name}`, async () => {
      mocks.getEffective.mockResolvedValue(effective)
      render(<CreateCAModal open onClose={vi.fn()} cas={[]} onSuccess={vi.fn()} />)
      const expected = allowedCaKeys(limits(effective.data))
      const families = [...new Set(expected.map(([a]) => a))]
      await waitFor(() => expect(values('common.keyAlgorithm')).toEqual(families))
      expect(await formKeys()).toEqual(expected)
    })
  }
})
