import { test, expect, createCA, issueCert, uid } from './support/fixtures'

// The content of the detached windows follows the window's own size, never the browser's: an authority
// scrolls to its last section, a low certificate keeps its tabs, the heading wraps without overlap, a wide
// authority goes to two columns, the comparison keeps a useful table (RSZ2)

type Rect = { x: number; y: number; w: number; h: number }

const box = async (locator) => (await locator.boundingBox())!

// One window of `kind` over `path`, at `rect`, as the session keeps it across a reload
async function openWindow(page, path: string, kind: string, ids: Array<number | string>, rect: Rect) {
  const key = `${kind}:${ids.join(',')}`
  if (!page.url().includes(path)) await page.goto(path)
  await page.evaluate(([k, kd, list, r]) => {
    sessionStorage.setItem('ucm-detached', JSON.stringify({
      windows: [{ key: k, uid: 'w-fit', kind: kd, ids: list.map(String), title: '', z: 1 }], rects: { [k]: r }, maxed: {},
    }))
  }, [key, kind, ids, rect] as const)
  await page.reload()
  const win = page.locator(`[data-detached="${key}"]`)
  await expect(win).toBeVisible()
  const r = await box(win)
  expect([Math.round(r.width), Math.round(r.height)]).toEqual([rect.w, rect.h])
  return win
}

// The certificate read as a post-quantum one (nothing is written): a second badge, and PKCS#12 and JKS unavailable at length
async function readAsPostQuantum(page, id: number) {
  await page.route(`**/api/v2/certificates/${id}`, async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    let response, body
    try {
      response = await route.fetch()
      body = await response.json()
    } catch {
      return // a reload dropped the read: nobody is left to show it
    }
    Object.assign(body.data, { key_algo: 'ML-DSA-87', key_algorithm: 'ML-DSA-87', key_type: 'ML-DSA-87', key_size: null, post_quantum: true })
    return route.fulfill({ response, json: body }).catch(() => {})
  })
}

const language = (page, lng: string) => page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lng)

test('an authority window scrolls to its last section, at 600 x 600 and 360 x 360', async ({ page, api }) => {
  const ca = await createCA(api)
  for (const [w, h] of [[600, 600], [360, 360]]) {
    const win = await openWindow(page, '/cas', 'ca', [ca.id], { x: 40, y: 40, w, h })
    const side = win.getByTestId('ca-side')
    await expect(side.getByRole('heading', { name: 'Revocation' })).toBeVisible()
    const last = side.locator(':scope > section').last()
    await expect(last).toBeAttached()
    const body = await box(win.locator('.float-body'))
    await page.mouse.move(body.x + body.width / 2, body.y + body.height / 2)
    // The wheel on the body brings the authority's last section into the window
    await expect.poll(async () => {
      await page.mouse.wheel(0, 800)
      const l = await box(last)
      return l.y + l.height <= body.y + body.height + 1
    }, { message: `the last section in view at ${w} x ${h}` }).toBe(true)
  }
})

for (const lng of ['fr', 'de']) {
  test(`the heading of a certificate window wraps without overlap from 360 to 640 (${lng})`, async ({ page, api }) => {
    await language(page, lng)
    const ca = await createCA(api)
    const cert = await issueCert(api, ca.id, { cn: `${uid('heading')}-gateway.example.com` })
    await readAsPostQuantum(page, cert.id)
    await page.goto('/certificates')
    for (const w of [360, 420, 480, 560, 640]) {
      const win = await openWindow(page, '/certificates', 'certificate', [cert.id], { x: 40, y: 40, w, h: 600 })
      const heading = win.locator('.dock-heading')
      await expect(heading.locator('.actions .btn').first()).toBeVisible()
      await expect(heading.getByTestId('post-quantum-badge')).toBeVisible()
      const m = await heading.evaluate((head) => {
        const name = head.querySelector('h2')!
        const range = document.createRange()
        range.selectNodeContents(name)
        const parts = [
          { what: 'name', rects: [...range.getClientRects()] },
          ...[...head.querySelectorAll('.detail-title > :not(h2):not(svg)')].map((el) => ({ what: (el as HTMLElement).innerText, rects: [el.getBoundingClientRect()] })),
          ...[...head.querySelectorAll('.actions > *')].map((el) => ({ what: (el as HTMLElement).innerText || el.getAttribute('aria-label'), rects: [el.getBoundingClientRect()] })),
        ]
        const hits: string[] = []
        for (let i = 0; i < parts.length; i += 1) {
          for (let j = i + 1; j < parts.length; j += 1) {
            for (const a of parts[i].rects) for (const b of parts[j].rects) {
              const x = Math.min(a.right, b.right) - Math.max(a.left, b.left)
              const y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)
              if (x > 1 && y > 1) hits.push(`${parts[i].what} / ${parts[j].what}`)
            }
          }
        }
        const lines = new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size
        return { hits, nameWidth: Math.round(name.getBoundingClientRect().width), lines }
      })
      expect(m.hits, `overlaps at ${w}`).toEqual([])
      // The name keeps the width of its line: two lines at most, never a column of letters
      expect(m.nameWidth, `name width at ${w}`).toBeGreaterThanOrEqual(150)
      expect(m.lines, `name lines at ${w}`).toBeLessThanOrEqual(2)
    }
  })
}
