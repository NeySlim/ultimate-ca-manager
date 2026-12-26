import { test, expect, open, showEverySection } from './support/fixtures'

// Settings: the menu marks the section being read as the user scrolls (the last one begun under the top, the last one
// at the foot), never rewriting the address; a link clicked stays marked once its jump is over.
const marked = (page) => page.locator('#settings-toc a[aria-current="true"]').evaluateAll((els) => els.map((a) => (a as HTMLElement).dataset.jump))

// Scrolls by the wheel until the frame's top is 10 px under where a jump would put it (frames above may still grow)
const wheelTo = async (page, id: string) => {
  for (let i = 0; i < 10; i++) {
    const delta = await gap(page, id)
    if (Math.abs(delta) < 4) return
    await page.mouse.wheel(0, delta)
    await page.waitForTimeout(250)
  }
}
const gap = (page, id: string): Promise<number> => page.evaluate((sec) => {
  const el = document.getElementById(`set-sec-${sec}`) as HTMLElement
  const view = document.getElementById('view-scroll') as HTMLElement
  const own = view.scrollHeight > view.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(view).overflowY)
  const box = own ? view : document.documentElement
  const top = (own ? view.getBoundingClientRect().top : 0) + (parseFloat(getComputedStyle(box).scrollPaddingTop) || 0)
  return el.getBoundingClientRect().top - (parseFloat(getComputedStyle(el).scrollMarginTop) || 0) - top - 10
}, id)

test.describe('at 1489 x 971', () => {
  test.use({ viewport: { width: 1489, height: 971 } })

  test('the contents mark the section being read as the page scrolls, the last at the foot, the address untouched', async ({ page, api: _api }) => {
    await open(page, '/settings')
    await showEverySection(page)
    const view = (await page.locator('#view-scroll').boundingBox())!
    await page.mouse.move(view.x + view.width / 2, view.y + view.height / 2)
    await expect.poll(() => marked(page)).toEqual(['general'])
    for (const id of ['updates', 'scheduler', 'database']) {
      await wheelTo(page, id)
      await expect.poll(() => marked(page), { message: id }).toEqual([id])
    }
    // the foot: the last section, whatever its top
    const last = await page.locator('#settings-toc a[data-jump]').last().getAttribute('data-jump')
    await page.mouse.wheel(0, 100_000)
    await expect.poll(() => page.locator('#view-scroll').evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop)).toBeLessThanOrEqual(2)
    await expect.poll(() => marked(page)).toEqual([last])
    expect(new URL(page.url()).search).toBe('')
  })

  test('the contents name their four groups, About alone at the foot, in the order of the page', async ({ page, api: _api }) => {
    await open(page, '/settings')
    const toc = page.locator('#settings-toc')
    await expect(toc.getByRole('heading')).toHaveText(['Instance', 'Security and audit', 'Notifications and automation', 'Windows integrations'])
    const ids = await toc.locator('a[data-jump]').evaluateAll((els) => els.map((a) => (a as HTMLElement).dataset.jump))
    expect(ids.at(-1)).toBe('about')
    expect(await page.locator('[id^="set-sec-"]').evaluateAll((els) => els.map((e) => e.id.replace('set-sec-', '')))).toEqual(ids)
    // Each title sits over its own links, no label cut
    const tops = await toc.locator('h2, a[data-jump]').evaluateAll((els) => els.map((e) => e.getBoundingClientRect().top))
    expect([...tops].sort((a, b) => a - b)).toEqual(tops)
    expect(await toc.locator('h2, a[data-jump] span').evaluateAll((els) => els.filter((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== 'inline').length)).toBe(0)
    // The last entry reached by its link, marked at the foot of the page
    await toc.locator('a[data-jump="about"]').click()
    await expect(page.locator('#set-title-about')).toBeFocused()
    await expect.poll(() => marked(page)).toEqual(['about'])
  })

  test('a link clicked stays marked through its jump and after it', async ({ page, api: _api }) => {
    await open(page, '/settings')
    await showEverySection(page)
    // from the top, a jump down to the database passes the scheduler
    await page.locator('#settings-toc a[data-jump="database"]').click()
    await expect(page.locator('#set-title-database')).toBeFocused()
    await expect.poll(() => marked(page)).toEqual(['database'])
    await page.waitForTimeout(600)
    expect(await marked(page)).toEqual(['database'])
    await expect(page).toHaveURL(/[?&]tab=database\b/)
    // up to the updates, whose jump crosses the scheduler again
    await page.locator('#settings-toc a[data-jump="updates"]').click()
    await page.waitForTimeout(600)
    expect(await marked(page)).toEqual(['updates'])
  })

  test('a scroll with no input event during a jump moves the mark once the jump is over', async ({ page, api: _api }) => {
    await open(page, '/settings')
    await showEverySection(page)
    // a jump that moves nothing (General is already in place): no scrollend comes, the jump holds until its delay
    await page.locator('#settings-toc a[data-jump="general"]').click()
    await expect.poll(() => marked(page)).toEqual(['general'])
    // meanwhile a scroll bar or a reader moves the page to the database, with no wheel, key nor pointer
    await page.waitForTimeout(200)
    await page.evaluate(() => document.getElementById('set-sec-database')!.scrollIntoView({ block: 'start' }))
    await expect.poll(() => marked(page), { timeout: 4000 }).toEqual(['database'])
  })
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('the jump select shows the section being read', async ({ page, api: _api }) => {
    await open(page, '/settings')
    const select = page.locator('#settings-jump')
    await expect(select).toHaveValue('general')
    await page.mouse.move(195, 500)
    for (const id of ['scheduler', 'database']) {
      await wheelTo(page, id)
      await expect(select, id).toHaveValue(id)
    }
    expect(new URL(page.url()).search).toBe('')
  })
})
