/** Playwright's limit for one test (playwright.config.ts): a seed lock older than it has no living maker. */
export const TEST_TIMEOUT_MS = 60_000
/** What a test waits for a seed another worker is making: less than its own limit. */
export const SEED_WAIT_MS = 45_000
/** A restore, answered within the server's bounded wait (JOB_WAIT_SECONDS, 25 s) or followed as a job until it
 *  has committed; then its report, once signed in again. */
export const RESTORE_JOB_MS = 120_000
export const RESTORE_REPORT_MS = 60_000
