import { test, expect } from './support/fixtures'

// The page polls: a route handler can still be answering when its test ends, which fails nothing
test('a route still answering when the test ends does not fail it', async ({ page }) => {
  let asked = () => {}
  const met = new Promise<void>((resolve) => { asked = resolve })
  await page.route('**/api/v2/health*', async (route) => {
    const response = await route.fetch()
    asked()
    // Read until the test is over: without the release in fixtures.ts its context closes meanwhile
    for (let i = 0; i < 200; i++) {
      await response.json()
      await new Promise((resolve) => setTimeout(resolve, 5))
    }
    await route.fulfill({ response })
  })
  await page.goto('/login')
  await page.evaluate(() => { void fetch('/api/v2/health') })
  await met
  expect(page.url()).toContain('/login')
})
