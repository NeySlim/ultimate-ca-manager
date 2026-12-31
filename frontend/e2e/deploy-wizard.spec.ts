import { test, expect, uid, createCA, issueCert } from './support/fixtures'

// No SSH server here: the path a failed test takes, the certificate picked above the assistant, the last step
test('the deployment assistant from the Deployment page: verdict, picker above it, files, renewal state', async ({ page, api }) => {
  test.setTimeout(180_000)
  const ca = await createCA(api)
  const cert = await issueCert(api, ca.id)
  const name = uid('dw')
  try {
    await page.goto('/deployment')
    // In the head, or in the empty list: another test may have a target there
    await page.getByRole('main').getByRole('button', { name: 'Deploy a certificate' }).first().click()
    const wizard = page.getByTestId('deploy-wizard')
    const title = wizard.locator('#deploy-wizard-step-title')
    await expect(title).toHaveText('Target')
    // The targets are read first: with some, one is proposed beside the choice of a new one
    const create = wizard.getByLabel('Create a target')
    await expect(create.or(wizard.locator('#deploy-wizard-name')).first()).toBeVisible()
    if (await create.count()) await create.check()

    // A port nothing listens on: the test answers unreachable
    await wizard.locator('#deploy-wizard-name').fill(name)
    await wizard.locator('#deploy-wizard-user').fill('ucm-deploy')
    await wizard.locator('#deploy-wizard-host').fill('127.0.0.1')
    await wizard.locator('#deploy-wizard-port').fill('1')
    await wizard.locator('#deploy-wizard-next').click()
    await expect(title).toHaveText('Access')
    await expect(wizard.getByTestId('deploy-wizard-public-key')).toContainText('ucm-deploy')
    await expect(wizard.getByTestId('deploy-wizard-authorize-command')).toContainText('authorized_keys')

    await wizard.locator('#deploy-wizard-next').click()
    const problem = wizard.getByTestId('deploy-wizard-problem')
    await expect(problem.getByRole('alert')).toContainText('The test failed')
    await expect(problem).toBeFocused()
    await problem.getByRole('button', { name: 'Continue anyway' }).click()
    await expect(title).toHaveText('Files')

    // The picker opens above the assistant; Escape closes the picker alone
    await wizard.getByRole('button', { name: 'Choose' }).click()
    const picker = page.getByTestId('certificate-picker')
    await expect(picker).toBeVisible()
    const box = (await picker.boundingBox())!
    const onTop = await page.evaluate(([x, y]) => !!document.elementFromPoint(x, y)?.closest('[data-testid="certificate-picker"]'),
      [box.x + box.width / 2, box.y + 40])
    expect(onTop).toBe(true)
    await page.keyboard.press('Escape')
    await expect(picker).toBeHidden()
    await expect(wizard).toBeVisible()
    await expect(title).toHaveText('Files')

    await wizard.getByRole('button', { name: 'Choose' }).click()
    await picker.getByRole('searchbox').fill(cert.cn ?? cert.common_name)
    // The shared database holds other certificates: wait for the search to narrow the list to this one
    await picker.locator('.command-result', { hasText: cert.cn ?? cert.common_name }).first().click()
    await expect(picker).toBeHidden()
    await expect(wizard.getByTestId('deploy-wizard-certificate')).toContainText(cert.cn ?? cert.common_name)

    await wizard.locator('#deploy-wizard-cert-path').fill(`/tmp/${name}/app.pem`)
    await wizard.locator('#deploy-wizard-next').click()
    await expect(title).toHaveText('Delivery and renewal')
    await expect(wizard.getByTestId('deploy-wizard-delivery')).toBeVisible()
    const renewal = wizard.getByTestId('deploy-wizard-renewal')
    await expect(renewal).toHaveAttribute('data-reason', /^(covered|disabled)$/)
    await expect(renewal).toContainText('Automatic renewal')

    // On a phone: the step bar keeps one line, the public key stays inside its frame
    await page.setViewportSize({ width: 390, height: 844 })
    await wizard.locator('ol.steps').getByRole('button', { name: /Access/ }).click()
    await expect(title).toHaveText('Access')
    // One line: every step overlaps the first one's height, and the bar does not scroll sideways
    const bar = await wizard.locator('ol.steps').evaluate((ol) => {
      const rects = [...ol.children].map((li) => li.getBoundingClientRect())
      return { rects: rects.map((r) => [Math.round(r.top), Math.round(r.bottom)]), overflow: ol.scrollWidth - ol.clientWidth }
    })
    const [first] = bar.rects
    expect(bar.rects.every(([top, bottom]) => top < first[1] && bottom > first[0]), JSON.stringify(bar.rects)).toBe(true)
    expect(bar.overflow).toBeLessThanOrEqual(1)
    const key = wizard.getByTestId('deploy-wizard-public-key')
    const fit = await key.evaluate((el) => {
      const frame = el.closest('dialog')!.getBoundingClientRect()
      const own = el.getBoundingClientRect()
      return { scroll: el.scrollWidth - el.clientWidth, right: own.right - frame.right }
    })
    expect(fit.scroll).toBeLessThanOrEqual(1)
    expect(fit.right).toBeLessThanOrEqual(0)
    await wizard.getByRole('button', { name: 'Close', exact: true }).click()
    await expect(wizard).toBeHidden()
  } finally {
    const targets = (await api.get('/deploy/targets')) as { id: number, name: string }[]
    for (const target of targets.filter((x) => x.name === name)) {
      const bindings = (await api.get(`/deploy/bindings?target_id=${target.id}`)) as { id: number }[]
      for (const b of bindings) await api.del(`/deploy/bindings/${b.id}`)
      await api.del(`/deploy/targets/${target.id}`)
    }
    await api.del(`/certificates/${cert.id}`).catch(() => {})
  }
})
