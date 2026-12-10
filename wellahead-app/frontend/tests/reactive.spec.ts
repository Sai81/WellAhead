import { expect, test, type Page } from '@playwright/test'

async function openCheckIn(page: Page) {
  await page.goto('/')
  await page.getByRole('navigation', { name: 'Views' }).getByRole('link', { name: 'Back on track' }).click()
  await expect(page.getByRole('heading', { name: 'Back on track', level: 1 })).toBeVisible()
}

test('a flagged drop leads to a question, then a reviewed plan the student can start', async ({ page }) => {
  await openCheckIn(page)
  await page.getByRole('button', { name: 'Run check-in' }).click()

  const steps = page.getByRole('region', { name: 'Daily steps' })
  await expect(steps).toContainText('Changed')
  await expect(steps).toContainText('missing, not counted')
  await expect(page.getByRole('region', { name: 'Main sleep' })).toContainText('Steady')

  const send = page.getByRole('button', { name: 'Send answers' })
  await expect(send).toBeDisabled()
  await page.getByRole('button', { name: 'Something else' }).click()
  await expect(send).toBeDisabled() // "Something else" needs a few words
  await page.getByLabel('Tell us a little more').fill('Group project all week')
  await page.getByRole('button', { name: 'Mostly sitting or studying' }).click()
  await send.click()

  await expect(page.getByText('Your answer: Mostly sitting or studying')).toBeVisible()
  const plan = page.getByRole('article').filter({ hasText: 'Your 3-day plan' })
  const items = plan.getByRole('listitem')
  await expect(items).toHaveCount(2)
  const start = plan.getByRole('button', { name: 'Start 3-day plan' })
  await expect(start).toBeDisabled()

  // e) mark each item feasible or not, i) Continue
  await items.nth(0).getByRole('button', { name: 'Looks good' }).click()
  await items.nth(1).getByRole('button', { name: 'Doesn’t fit' }).click()
  const proceed = plan.getByRole('button', { name: 'Continue' })
  await proceed.click()

  // a) b) COM-B questions open right under the item, one at a time
  const asked = items.nth(1)
  await expect(asked).toContainText('tricky for the 15-minute walk')
  await expect(asked).not.toContainText('Which time would suit you better?')
  const find = plan.getByRole('button', { name: 'Find a new time' })
  await expect(find).toBeDisabled()
  await asked.getByRole('button', { name: "I'll be too tired then" }).click()
  await asked.getByRole('button', { name: 'Evening' }).click()
  await find.click()

  // c) d) the new time replaces the item in place
  await expect(items.nth(1)).toContainText('New time')
  await expect(items.nth(1)).toContainText('Easier on your energy')
  await expect(items.nth(1)).toContainText('10-minute walk')

  // k) still doesn't fit: back to a) for a second round
  await items.nth(1).getByRole('button', { name: 'Doesn’t fit' }).click()
  await proceed.click()
  await items.nth(1).getByLabel('Or say it in your own words').fill('I have a lab then')
  await items.nth(1).getByRole('button', { name: 'Any free time' }).click()
  await plan.getByRole('button', { name: 'Find a new time' }).click()
  await expect(items.nth(1)).toContainText('Fits your schedule')

  // j) everything feasible: the plan starts and the journey ends
  await items.nth(1).getByRole('button', { name: 'Looks good' }).click()
  await expect(plan).toContainText('Everything works.')
  await start.click()
  await expect(plan.getByRole('status')).toContainText('Plan started')
})

test('feeling unwell exits coaching instead of producing a plan', async ({ page }) => {
  await openCheckIn(page)
  await page.getByRole('button', { name: 'Run check-in' }).click()
  await page.getByRole('button', { name: 'Felt unwell' }).click()
  await page.getByRole('button', { name: 'Send answers' }).click()
  await expect(page.getByRole('heading', { name: 'Let’s pause the routine plan' })).toBeVisible()
  await expect(page.getByText('Your 3-day plan')).toHaveCount(0)
})

test('testing options cover sparse data and the no-clarification baseline', async ({ page }) => {
  await openCheckIn(page)
  await page.getByText('Testing options').click()
  await page.getByLabel('Health data').selectOption('sparse')
  await page.getByRole('button', { name: 'Run check-in' }).click()
  await expect(page.getByRole('heading', { name: 'Not enough data to compare yet' })).toBeVisible()

  await page.getByLabel('Health data').selectOption('routine')
  await page.getByLabel('Calendar').selectOption('denied')
  await page.getByLabel('Ask clarifying questions').uncheck()
  await page.getByRole('button', { name: 'Run again' }).click()
  await expect(page.getByText('Calendar unavailable (missing_scope)')).toBeVisible()
  await expect(page.getByText('quick question')).toHaveCount(0)
  await expect(page.getByText('Your 3-day plan')).toBeVisible()
})
