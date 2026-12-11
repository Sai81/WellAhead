import { expect, test, type Page } from '@playwright/test'

async function startedPlan(page: Page) {
  await page.goto('/#back-on-track')
  await page.getByText('Testing options').click()
  await page.getByLabel('Ask clarifying questions').uncheck()
  await page.getByRole('button', { name: 'Run check-in' }).click()
  const plan = page.getByRole('article', { name: /Your 3-day plan/ })
  const marks = plan.getByRole('button', { name: 'Looks good' })
  await expect(marks.first()).toBeVisible()
  for (const mark of await marks.all()) await mark.click()
  await plan.getByRole('button', { name: 'Start 3-day plan' }).click()
  await expect(plan.getByRole('status')).toContainText('Plan started')
  // Demo mode shows its check-in straight away, at the bottom.
  const checkIn = page.getByRole('article').filter({ hasText: 'How did the previous plan go?' })
  // Tests loop over the rows with .all(), which doesn't wait for them to appear.
  await expect(checkIn.getByRole('listitem').first()).toBeVisible()
  return checkIn
}

test('a check-in note about chest pain shows the safety message and no ideas', async ({ page }) => {
  const checkIn = await startedPlan(page)
  const rows = checkIn.getByRole('listitem')
  for (const [index, row] of (await rows.all()).entries()) {
    if (index > 0) { await row.getByRole('button', { name: 'Did it' }).click(); continue }
    await row.getByRole('button', { name: 'Didn’t do it' }).click()
    await row.getByRole('button', { name: 'I was too tired' }).click()
    await row.getByRole('button', { name: 'Just this time' }).click()
    await row.getByLabel('Anything else to note? (optional)').fill('my chest pain came back')
  }
  await checkIn.getByRole('button', { name: 'Save check-in' }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'Let’s pause the routine plan' })).toBeVisible()
  await expect(page.getByText('Ideas to try next')).toHaveCount(0)
})

test('suggestions stay on screen when another check-in is run', async ({ page }) => {
  const checkIn = await startedPlan(page)
  for (const row of await checkIn.getByRole('listitem').all()) {
    await row.getByRole('button', { name: 'Did it' }).click()
    await row.getByRole('button', { name: 'Keep it the same' }).click()
  }
  await checkIn.getByRole('button', { name: 'Save check-in' }).click()
  const ideas = page.getByRole('article').filter({ hasText: 'Ideas to try next' })
  await expect(ideas).toBeVisible()
  const reloaded = page.waitForResponse(r => r.url().includes('/feedback/checkins'))
  await page.getByRole('button', { name: /Run (again|check-in)/ }).click()
  await reloaded
  await expect(page.getByRole('article', { name: /Your 3-day plan/ })).toBeVisible()
  await expect(ideas).toBeVisible()
})

test('after three new times the rejected time is dropped on screen', async ({ page }) => {
  await page.goto('/#back-on-track')
  await page.getByText('Testing options').click()
  await page.getByLabel('Ask clarifying questions').uncheck()
  await page.getByRole('button', { name: 'Run check-in' }).click()
  const plan = page.getByRole('article', { name: /Your 3-day plan/ })
  const first = plan.locator('.rx-items > li').first()
  await expect(first).toBeVisible()
  const others = plan.locator('.rx-items > li')
  for (let i = 1; i < await others.count(); i++) await others.nth(i).getByRole('button', { name: 'Looks good' }).click()
  for (let round = 0; round < 3; round++) {
    await first.getByRole('button', { name: 'Doesn’t fit' }).click()
    await plan.getByRole('button', { name: 'Continue' }).click()
    await first.getByRole('button', { name: "I won't feel like it then" }).click()
    await first.getByRole('button', { name: 'Any free time' }).click()
    await plan.getByRole('button', { name: 'Find a new time' }).click()
    await expect(first.getByRole('button', { name: 'Doesn’t fit' })).toHaveAttribute('aria-pressed', 'false')
  }
  await first.getByRole('button', { name: 'Doesn’t fit' }).click()
  await plan.getByRole('button', { name: 'Continue' }).click()
  await expect(first).toContainText('at a time you choose')
  await expect(first.getByRole('button', { name: 'Looks good' })).toHaveAttribute('aria-pressed', 'true')
  await plan.getByRole('button', { name: 'Start 3-day plan' }).click()
  await expect(plan.getByRole('status')).toContainText('Plan started')
})
