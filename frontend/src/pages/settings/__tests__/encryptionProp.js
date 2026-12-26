import { vi } from 'vitest'

/** What useKeyEncryption gives the security section: a status, and spies for its operations. */
export const encryptionProp = (status = null, extra = {}) => ({
  status, secrets: null, busy: false, sessionBusy: false, dialogs: null, ask: vi.fn(),
  encryptRemaining: vi.fn(), rotateDataKey: vi.fn(), rotateSessionKey: vi.fn(), downloadMasterKey: vi.fn(), ...extra,
})
