import { test, expect, createCA } from './support/fixtures'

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
