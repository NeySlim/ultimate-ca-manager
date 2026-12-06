import { test, expect, createCA, issueCert, uid } from './support/fixtures'

// #479: once its intermediate CA is revoked, a certificate it issued is no longer « Valid » alone: a red
// « CA revoked » mark names the CA, the « Revoked chain » tab selects it, and the inspector says why
test('revoking an intermediate marks the certificates it issued', async ({ page, api }) => {
  const root = await createCA(api)
  const sub = await createCA(api, { parentCAId: root.id })
  const prefix = uid('chainrev')
  const under = await issueCert(api, sub.id, { cn: `${prefix}-under.example.com` })
  const sound = await issueCert(api, root.id, { cn: `${prefix}-sound.example.com` })
  await api.post(`/cas/${sub.id}/revoke`, { reason: 'cACompromise' })

  await page.goto('/certificates')
  const main = page.getByRole('main')
  await main.getByRole('searchbox').fill(prefix)
  const table = page.getByRole('region', { name: 'Certificates table' })
  const rowOf = (cn: string) => table.getByRole('row').filter({ has: page.getByRole('button', { name: cn, exact: true }) })
  await expect(rowOf(sound.common_name)).toBeVisible()
  const mark = rowOf(under.common_name).getByTestId('chain-revoked-mark')
  await expect(mark).toHaveText(/CA revoked/)
  await expect(mark).toHaveAttribute('title', new RegExp(`^${sub.common_name} was revoked on .+ \\(CA compromise\\)$`))
  await expect(rowOf(under.common_name).getByText('Valid', { exact: true })).toBeVisible()
  await expect(rowOf(sound.common_name).getByTestId('chain-revoked-mark')).toHaveCount(0)

  // The tab of the revoked chains: in the address, the sound certificate out
  await main.getByRole('button', { name: /^Revoked chain/ }).click()
  await expect(page).toHaveURL(/[?&]view=chain_revoked/)
  await expect(rowOf(sound.common_name)).toBeHidden()
  await expect(rowOf(under.common_name)).toBeVisible()

  // The inspector: the mark beside the state, the notice in Overview, the warning and the CA in Chain
  await table.getByRole('button', { name: under.common_name, exact: true }).click()
  const dock = page.locator('#inspector')
  await expect(dock.getByRole('heading', { name: under.common_name })).toBeVisible()
  await expect(dock.getByTestId('chain-revoked-notice')).toContainText(`This chain no longer validates. ${sub.common_name} was revoked`)
  await dock.locator('[data-detail-tab="chain"]').click()
  await expect(dock.getByTestId('chain-revoked-warning')).toContainText('This chain no longer validates.')
  const revoked = dock.locator('.chain-box.revoked')
  await expect(revoked).toHaveCount(1)
  await expect(revoked).toContainText(sub.common_name)
  await expect(revoked).toContainText(/Revoked · .+ · CA compromise/)
})
