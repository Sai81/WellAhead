import { expect, test } from '@playwright/test'

test('a saved goal survives reload, leaves Your usual intact, and can be reset', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('Synthetic demo data')).toBeVisible()
  const steps = page.getByRole('article', { name: 'Daily steps' })
  const usual = steps.getByLabel('Your usual Daily steps')
  await expect(usual).toHaveText(/\d/)
  const initialUsual = await usual.innerText()
  const goal = steps.getByRole('spinbutton', { name: 'Goal (steps)' })
  await goal.fill('8200')
  await steps.getByRole('button', { name: 'Save Daily steps goal' }).click()
  await expect(steps.getByText('Goal saved.')).toBeVisible()
  await expect(steps.getByText('goal 8,200')).toBeVisible() // shown at once, not only after reload
  await page.reload()
  await expect(goal).toHaveValue('8200')
  await expect(usual).toHaveText(initialUsual)
  await steps.getByRole('button', { name: 'Reset Daily steps goal' }).click()
  await expect(steps.getByText('Goal reset.')).toBeVisible()
  await expect(steps.getByText('no goal set')).toBeVisible()
  await page.reload()
  await expect(goal).toHaveValue('')
  await expect(usual).toHaveText(initialUsual)
})

test('the check-in compares with a goal saved on the dashboard', async ({ page }) => {
  await page.goto('/')
  const steps = page.getByRole('article', { name: 'Daily steps' })
  await steps.getByRole('spinbutton', { name: 'Goal (steps)' }).fill('9000')
  await steps.getByRole('button', { name: 'Save Daily steps goal' }).click()
  await expect(steps.getByText('Goal saved.')).toBeVisible()

  await page.getByRole('navigation', { name: 'Views' }).getByRole('link', { name: 'Back on track' }).click()
  await page.getByRole('button', { name: 'Run check-in' }).click()
  await expect(page.getByRole('region', { name: 'Daily steps' })).toContainText('vs goal 9,000 steps')
  await expect(page.getByText(/below your goal 9,000/)).toBeVisible()
})
