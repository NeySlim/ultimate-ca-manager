import { test, expect, createCA, createUser, issueCert, uid } from './support/fixtures'

// The actions of the panel follow the object's name, never at the far end of the page: under the list on its line,
// beside the list under it;
// a very long name is cut there (its tooltip gives it whole), folded here, before it pushes a button out of the panel.
const LONG = (tag: string) => `${tag} ${'NORTHERN GATEWAY ANCHOR OF THE PARTNERS '.repeat(8)}`.slice(0, 199) + 'Z'
const rect = async (locator) => (await locator.boundingBox())!
const centre = (b) => ({ x: b.x + b.width / 2, y: b.y + b.height / 2 })

// An account of the test's own: the place of the panel is its preference
async function own(api, signIn, position: string) {
  const user = await createUser(api, 'admin')
  const session = await signIn(user.username, user.password)
  await session.api.put('/account/preferences', { inspector: { position, height: 278, width: 460 } })
  return session.page
}

async function openByName(page, path: string, name: string) {
  await page.goto(path)
  const main = page.getByRole('main')
  await main.getByRole('searchbox').fill(name.slice(0, 40))
  const row = main.getByRole('button', { name, exact: true })
  const from = centre(await rect(row))
  await row.click()
  const dock = page.locator('#inspector')
  await expect(dock.locator('.dock-heading .actions .btn').first()).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  return { from, heading: dock.locator('.dock-heading'), dock }
}

for (const [width, height] of [[1440, 900], [1920, 1080]]) {
  test.describe(`at ${width} px`, () => {
    test.use({ viewport: { width, height } })

    test('under the list, Export is near the name clicked, 20 px after the pill', async ({ api, signIn }) => {
      const page = await own(api, signIn, 'bottom')
      const cert = await issueCert(api, (await createCA(api)).id)
      const { from, heading } = await openByName(page, '/certificates', cert.common_name)
      const to = centre(await rect(heading.getByRole('button', { name: 'Export' })))
      expect(Math.hypot(to.x - from.x, to.y - from.y)).toBeLessThan(620)
      const title = await rect(heading.locator('.detail-title'))
      const actions = await rect(heading.locator('.actions'))
      expect(Math.round(actions.x - (title.x + title.width))).toBe(20)
    })

    for (const position of ['right', 'bottom']) test(`a name of 200 characters is ${position === 'bottom' ? 'cut' : 'folded on its lines'}, the buttons stay whole in the panel (${position})`, async ({ api, signIn }) => {
      const page = await own(api, signIn, position)
      const cert = await issueCert(api, (await createCA(api)).id)
      const name = LONG(uid('anchor'))
      expect(name).toHaveLength(200)
      await api.post('/truststore', { name, certificate_pem: cert.pem, purpose: 'custom' })
      const { heading, dock } = await openByName(page, '/truststore', name)
      const panel = await rect(dock)
      for (const button of await heading.locator('.actions > *').all()) {
        const b = await rect(button)
        expect(b.x).toBeGreaterThanOrEqual(panel.x)
        expect(b.x + b.width).toBeLessThanOrEqual(panel.x + panel.width)
        expect(await button.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
      }
      const title = heading.getByRole('heading', { name })
      expect(await title.evaluate((el) => [el.scrollWidth > el.clientWidth, getComputedStyle(el).textOverflow])).toEqual(position === 'bottom' ? [true, 'ellipsis'] : [false, 'clip'])
      await expect(title).toHaveAttribute('title', name)
      // One line under the list: the name, its pill and the buttons
      if (position === 'bottom') expect((await rect(heading)).height).toBeLessThanOrEqual(50)
    })
  })
}
