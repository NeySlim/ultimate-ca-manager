import { defineConfig, devices } from '@playwright/test'
import { fileURLToPath } from 'node:url'
import { parsePart, specsOfOtherParts } from './e2e/support/parts'
import { TEST_TIMEOUT_MS } from './e2e/support/timeouts'

// The suite runs against the instance scripts/ci/e2e.sh starts (UCM_E2E_BASE_URL, UCM_E2E_MANAGED=1).
// e2e/lab needs external services: it runs only when UCM_LAB=1 is set.
const lab = process.env.UCM_LAB === '1'
// A restore replaces the whole database: never on an instance the script did not start
const managed = process.env.UCM_E2E_MANAGED === '1' && !lab
const desktop = { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } }
const RESTORE = /backup-restore\.spec\.ts/
// The overview lists the six latest operations: its tests need to be the only ones acting
const OVERVIEW = /overview\.spec\.ts/
// Saving mTLS settings reloads the TLS listener under every other test, and it switches services off
const MTLS = /settings-mtls-ca\.spec\.ts/
const LAB = lab ? [] : ['lab/**']
// The CI's parts (UCM_E2E_PART=k/n, one instance each); the projects that run alone stay on the last
const here = (path: string) => fileURLToPath(new URL(path, import.meta.url))
const part = parsePart(process.env.UCM_E2E_PART)
const ELSEWHERE = part
  ? specsOfOtherParts(here('./e2e'), here('../scripts/ci/e2e-durations.txt'), part)
    .map((spec) => `**/e2e/${spec}`)
  : []
const alone = !part || part.k === part.n

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/support/global-setup.ts',
  globalTeardown: './e2e/support/global-teardown.ts',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  // A flaky test is fixed, never replayed
  retries: 0,
  workers: process.env.CI ? 4 : 2,
  timeout: TEST_TIMEOUT_MS,
  expect: { timeout: 15_000 },
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  outputDir: 'test-results',
  use: {
    baseURL: process.env.UCM_E2E_BASE_URL,
    ignoreHTTPSErrors: true,
    // By exception, Chromium replays each pending connection and may drop a request (ERR_TOO_MANY_RETRIES)
    launchOptions: { args: ['--ignore-certificate-errors'] },
    locale: 'en-US',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  projects: [
    { name: 'chromium', use: desktop, testIgnore: [...LAB, RESTORE, OVERVIEW, MTLS, ...ELSEWHERE] },
    ...(alone ? [{ name: 'overview', use: desktop, testMatch: [OVERVIEW], dependencies: ['chromium'], fullyParallel: false }] : []),
    // These change the whole instance: they run alone, last, and only on the script's own
    ...(managed && alone ? [
      { name: 'mtls', use: desktop, testMatch: [MTLS], dependencies: ['overview'], fullyParallel: false },
      // A restore replaces the database under every other test
      { name: 'restore', use: desktop, testMatch: [RESTORE], dependencies: ['mtls'], fullyParallel: false },
    ] : []),
  ],
})
