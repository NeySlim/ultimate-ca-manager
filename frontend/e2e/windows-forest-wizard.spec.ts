import type { Page } from '@playwright/test'
import { test, expect, createCA, type Api } from './support/fixtures'

// Both tests set the shared SPN and put it back: one after the other
test.describe.configure({ mode: 'serial' })

// The test instance has no GSSAPI: its settings read is answered with the library present, so step 1
// lets the wizard on; every write below goes to the real routes.
async function withKerberosLibrary(page: Page) {
  await page.route(/\/api\/v2\/windows-profiles\/settings(\?|$)/, async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    const response = await route.fetch()
    const body = await response.json()
    body.data.library_available = true
    await route.fulfill({ response, json: body })
  })
}

// A realm no other test uses: its connector and its profile are named after it
const freshRealm = () => `W${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`.toUpperCase()

type Made = { realm: string, caId?: number, connectorId?: number, profileId?: number, settings?: Record<string, unknown> }

async function cleanUp(api: Api, made: Made) {
  if (made.profileId) await api.del(`/windows-profiles/${made.profileId}`)
  if (made.connectorId) await api.del(`/ad-connectors/${made.connectorId}`)
  if (made.caId) await api.del(`/cas/${made.caId}`)
  if (made.settings) {
    const { xcep_enabled, kerberos_enabled, kerberos_spn } = made.settings
    await api.patch('/windows-profiles/settings', { xcep_enabled, kerberos_enabled, kerberos_spn: kerberos_spn || '' })
  }
}

// Steps 1 to 3 through the wizard: the shared switches and SPN, a connector to a closed port, the profile
async function walkToKeytab(page: Page, api: Api, made: Made, check: () => Promise<void> = async () => {}) {
  made.settings = await api.get('/windows-profiles/settings')
  const ca = await createCA(api)
  made.caId = ca.id
  await page.goto('/settings?tab=xcepWstep')
  await page.getByRole('button', { name: 'Add a forest' }).first().click()
  const wizard = page.getByTestId('windows-forest-wizard')
  const title = wizard.locator('#forest-wizard-step-title')
  const next = wizard.locator('#forest-wizard-next')

  await expect(title).toHaveText('Settings')
  await expect(next).toBeEnabled()
  await wizard.locator('#forest-wizard-host').fill('ucm-e2e.example.test')
  await check()
  await next.click()

  await expect(title).toHaveText('AD connector')
  await expect(wizard.locator('#forest-ad-port')).toHaveValue('636')
  await wizard.locator('#forest-ad-base-dn').fill(`DC=${made.realm.split('.')[0].toLowerCase()},DC=test`)
  await expect(wizard.locator('#forest-ad-name')).toHaveValue(made.realm)
  await wizard.locator('[id^="forest-ad-server-"]').first().fill('127.0.0.1')
  await wizard.locator('#forest-ad-port').fill('1')
  await wizard.locator('#forest-ad-bind-dn').fill(`CN=svc,DC=${made.realm.split('.')[0].toLowerCase()},DC=test`)
  await wizard.locator('#forest-ad-bind-password').fill('E2e-bind-Zq81')
  await check()
  await next.click()
  // Port 1 refuses at once: the values were tested, nothing is created yet
  const problem = wizard.getByTestId('forest-wizard-problem')
  await expect(problem).toContainText('The test failed', { timeout: 30_000 })
  expect((await api.get('/ad-connectors')).filter((c) => c.name === made.realm)).toEqual([])
  await check()
  await problem.getByRole('button', { name: 'Continue anyway' }).click()

  await expect(title).toHaveText('Profile', { timeout: 30_000 })
  const connector = (await api.get('/ad-connectors')).find((c) => c.name === made.realm)
  made.connectorId = connector?.id
  expect(connector).toMatchObject({ realm: made.realm, port: 1, use_ssl: true, verify_ssl: true, enabled: true })
  await expect(wizard.locator('#forest-wizard-profile-name')).toHaveValue(made.realm)
  await wizard.locator('#forest-wizard-profile-ca').selectOption(ca.refid)
  await check()
  await next.click()

  await expect(title).toHaveText('Keytab', { timeout: 30_000 })
  const profile = (await api.get(`/windows-profiles?q=${made.realm}`)).find((p) => p.realm === made.realm)
  made.profileId = profile?.id
  expect(profile).toMatchObject({ name: made.realm, realm: made.realm, connector_id: made.connectorId, issuing_ca_refid: ca.refid })
  return wizard
}

test('steps 1 to 3 save through the real routes', async ({ page, api }) => {
  test.setTimeout(120_000)
  const made: Made = { realm: `${freshRealm()}.TEST` }
  await withKerberosLibrary(page)
  try {
    const wizard = await walkToKeytab(page, api, made)
    const settings = await api.get('/windows-profiles/settings')
    expect(settings).toMatchObject({ xcep_enabled: true, kerberos_enabled: true, kerberos_spn: 'HTTP/ucm-e2e.example.test' })
    // The commands carry the host, the realm and the account
    await expect(wizard.getByTestId('forest-wizard-cmd-ktpass')).toHaveText(
      `ktpass /out ucm-${made.realm}.keytab /princ HTTP/ucm-e2e.example.test@${made.realm} /mapuser svc-ucm@${made.realm} +rndPass /crypto AES256-SHA1 /ptype KRB5_NT_PRINCIPAL`)

    await wizard.getByRole('button', { name: 'Close', exact: true }).click()
    await expect(wizard).toBeHidden()
    await expect(page.locator('#set-sec-xcepWstep')).toContainText(made.realm)
  } finally {
    await cleanUp(api, made)
  }
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('the wizard fits a phone width without horizontal overflow', async ({ page, api }) => {
    test.setTimeout(120_000)
    const made: Made = { realm: `${freshRealm()}.TEST` }
    await withKerberosLibrary(page)
    // Step 5 only needs a profile that holds a keytab: the profile read says so for this realm
    await page.route(/\/api\/v2\/windows-profiles\/\d+(\?|$)/, async (route) => {
      if (route.request().method() !== 'GET') return route.continue()
      const response = await route.fetch()
      const body = await response.json()
      if (body.data?.realm === made.realm) {
        body.data.keytab_set = true
        body.data.keytab_entries = [{ principal: `HTTP/ucm-e2e.example.test@${made.realm}`, realm: made.realm, kvno: 2, enctype: 18 }]
      }
      await route.fulfill({ response, json: body })
    })
    const wizard = page.getByTestId('windows-forest-wizard')
    const fits = async () => {
      const m = await wizard.evaluate((d) => {
        const box = d.getBoundingClientRect()
        // What a scrolling box (a table, a code block) holds may run past its own edge, not the dialog's
        const scrolls = (el: Element) => {
          for (let p = el.parentElement; p && p !== d; p = p.parentElement) {
            if (/(auto|scroll)/.test(getComputedStyle(p).overflowX)) return true
          }
          return false
        }
        const over = [...d.querySelectorAll('*')].filter((el) => {
          const r = el.getBoundingClientRect()
          return r.width > 0 && (r.right > box.right + 1 || r.left < box.left - 1) && !scrolls(el)
        }).map((el) => `${el.tagName.toLowerCase()}#${el.id}.${el.className}`)
        return { over, dialog: d.scrollWidth - d.clientWidth, page: document.documentElement.scrollWidth - window.innerWidth }
      })
      const step = await wizard.locator('#forest-wizard-step-title').textContent()
      expect(m.over, step!).toEqual([])
      expect(m.dialog, step!).toBeLessThanOrEqual(1)
      expect(m.page, step!).toBeLessThanOrEqual(0)
    }
    try {
      await walkToKeytab(page, api, made, fits)
      await fits()
      await wizard.locator('#forest-wizard-next').click()
      await expect(wizard.locator('#forest-wizard-step-title')).toHaveText('Stations', { timeout: 30_000 })
      await expect(wizard.getByTestId('forest-wizard-station-getCertificate')).toBeVisible()
      await fits()
      // The step bar stays on one line within the dialog
      const steps = wizard.locator('ol.steps')
      const spans = await steps.locator(':scope > li').evaluateAll((items) => items.map((li) => {
        const r = li.getBoundingClientRect()
        return [r.top, r.bottom]
      }))
      expect(spans).toHaveLength(5)
      // One line: every item overlaps every other vertically (the current one is a little taller)
      expect(Math.max(...spans.map(([top]) => top))).toBeLessThan(Math.min(...spans.map(([, bottom]) => bottom)))
    } finally {
      await cleanUp(api, made)
    }
  })
})
