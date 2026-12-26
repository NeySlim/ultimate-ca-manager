import { test, expect, uid } from './support/fixtures'

// #526: the custom payload of a webhook is written, read back and refused in its form
const TEMPLATE = '{"title": "UCM: {{event}}", "desp": "{{summary}}", "tags": ["UCM"]}'

for (const [label, viewport] of [['desktop', { width: 1440, height: 900 }], ['phone', { width: 390, height: 844 }]] as const) {
  test.describe(`webhook payload, ${label}`, () => {
    test.use({ viewport })

    test('a template is saved, read back, and a refused one says why under the field', async ({ page, api }) => {
      const hook = await api.post('/webhooks', { name: uid('payload'), url: 'https://10.255.1.1/hook', events: ['certificate.issued'], enabled: false })
      const read = async () => (await api.get(`/webhooks/${hook.id}`)).payload_template
      const dialog = page.getByRole('dialog', { name: 'Edit Webhook' })
      const field = dialog.locator('#webhook-payload')
      const group = dialog.getByRole('button', { name: 'Custom payload' })
      const edit = async () => {
        await page.goto('/settings?tab=webhooks')
        await page.getByRole('button', { name: `Other actions for ${hook.name}` }).click()
        await page.getByRole('menuitem', { name: 'Edit' }).click()
        await expect(dialog).toBeVisible()
      }
      try {
        await edit()
        await expect(field).toBeHidden()
        await group.click()
        await dialog.getByRole('button', { name: 'Insert an example' }).click()
        await expect(field).toHaveValue(/"title": "UCM: \{\{event\}\}"/)

        await field.fill('{"title": "{{certificate}}"}')
        await dialog.getByRole('button', { name: 'Save' }).click()
        const error = dialog.locator('#err-webhook-payload')
        await expect(error).toHaveText('Unknown template variable: certificate')
        await expect(field).toHaveAttribute('aria-invalid', 'true')
        expect(await read()).toBeNull()

        await field.fill(TEMPLATE)
        await expect(error).toHaveCount(0)
        await dialog.getByRole('button', { name: 'Save' }).click()
        await expect(dialog).toBeHidden()
        expect(await read()).toBe(TEMPLATE)

        await edit()
        await expect(field).toBeVisible()
        await expect(field).toHaveValue(TEMPLATE)
        await field.scrollIntoViewIfNeeded()
        // Nothing of the group is wider than the dialog
        expect(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().right <= innerWidth)).toBe(true)
        if (process.env.UCM_E2E_SHOTS) {
          await page.screenshot({ path: `${process.env.UCM_E2E_SHOTS}/${label}.png` })
          await field.fill('{"title": "{{certificate}}"}')
          await dialog.getByRole('button', { name: 'Save' }).click()
          await expect(error).toBeVisible()
          await error.scrollIntoViewIfNeeded()
          await page.screenshot({ path: `${process.env.UCM_E2E_SHOTS}/${label}-error.png` })
        }
      } finally {
        await api.del(`/webhooks/${hook.id}`)
      }
    })
  })
}
