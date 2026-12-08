import { test, expect, uid, createCA, issueCert } from './support/fixtures'
import type { Page } from '@playwright/test'

// #490: a CA that issued is deleted with its tree once its name is typed; a binding refuses the whole
const openDelete = async (page: Page, ca: { id: number, common_name: string }) => {
  await page.goto(`/cas?authority=${ca.id}`)
  const side = page.getByRole('complementary', { name: ca.common_name })
  await side.getByRole('button', { name: 'Other actions' }).click()
  await page.getByTestId('ca-actions-dialog').getByRole('button', { name: 'Delete' }).click()
  const dialog = page.getByTestId('ca-delete-tree-dialog')
  await expect(dialog).toBeVisible()
  return dialog
}

test('a root, its intermediate and their certificates go together once the name is typed', async ({ page, api }) => {
  const root = await createCA(api, { commonName: uid('tree-root') })
  const sub = await createCA(api, { parentCAId: root.id, commonName: uid('tree-sub') })
  await issueCert(api, root.id)
  await issueCert(api, sub.id)
  const dialog = await openDelete(page, root)

  await expect(dialog.getByTestId('ca-delete-tree-counts')).toHaveText('1 sub-CA and 2 certificates in all')
  const submit = dialog.getByTestId('ca-delete-tree-submit')
  await expect(submit).toBeDisabled()
  await dialog.getByTestId('ca-delete-tree-option').check()
  await expect(dialog.getByTestId('ca-delete-tree-stops')).toContainText('The CRL and the OCSP responder of these CAs stop')
  await dialog.getByTestId('ca-delete-tree-name').fill(root.descr)
  await expect(submit).toBeEnabled()
  await submit.click()
  await expect(dialog).toBeHidden()

  expect(await api.status('GET', `/cas/${root.id}`)).toBe(404)
  expect(await api.status('GET', `/cas/${sub.id}`)).toBe(404)
})

test('a SCEP profile on the intermediate refuses the whole, named in the dialog', async ({ page, api }) => {
  const root = await createCA(api, { commonName: uid('tree-root') })
  const sub = await createCA(api, { parentCAId: root.id, commonName: uid('tree-sub') })
  const slug = uid('scep').toLowerCase()
  await api.post('/scep/profiles', { name: slug, url_slug: slug, ca_id: sub.id, auto_approve: false })
  const dialog = await openDelete(page, root)

  await dialog.getByTestId('ca-delete-tree-option').check()
  const refusals = dialog.getByTestId('ca-delete-tree-refusals')
  await expect(refusals).toContainText(`${sub.descr}: Cannot delete CA: 1 SCEP profile(s) issue from it`)
  await expect(refusals).toContainText(`(${slug})`)
  await expect(dialog.getByTestId('ca-delete-tree-submit')).toBeDisabled()
  expect(await api.status('GET', `/cas/${root.id}`)).toBe(200)
})
