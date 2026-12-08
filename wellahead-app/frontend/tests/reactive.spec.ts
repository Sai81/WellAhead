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

  await items.nth(0).getByRole('button', { name: 'Looks good' }).click()
  await items.nth(1).getByRole('button', { name: 'Doesn’t fit' }).click()
  await items.nth(1).getByRole('button', { name: 'I have other plans' }).click()
  await expect(items.nth(1)).toContainText('Revised ✓')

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

test('after starting a plan the student can check in on how it went', async ({ page }) => {
  await openCheckIn(page)
  await page.getByText('Testing options').click()
  await page.getByLabel('Ask clarifying questions').uncheck()
  await page.getByRole('button', { name: 'Run check-in' }).click()

  const plan = page.getByRole('article').filter({ hasText: 'Your 3-day plan' })
  const items = plan.getByRole('listitem')
  await expect(items).toHaveCount(2)
  await items.nth(0).getByRole('button', { name: 'Looks good' }).click()
  await items.nth(1).getByRole('button', { name: 'Looks good' }).click()
  await plan.getByRole('button', { name: 'Start 3-day plan' }).click()
  await expect(plan.getByRole('status')).toContainText('Plan started')

  const checkIn = page.getByRole('article').filter({ hasText: 'How did your plan go?' })
  const save = checkIn.getByRole('button', { name: 'Save check-in' })
  await expect(save).toBeDisabled()
  const rows = checkIn.getByRole('listitem')
  await rows.nth(0).getByRole('button', { name: 'Did it' }).click()
  await rows.nth(1).getByRole('button', { name: 'Didn’t fit after all' }).click()
  await rows.nth(1).getByLabel('Anything else to note? (optional)').fill('Lab ran late')
  await save.click()

  // Follow-up: one item at a time, then a tailored suggestion the student keeps or dismisses.
  const shaping = page.getByRole('article').filter({ hasText: 'Shaping your next plan' })
  await expect(shaping).toContainText('Plans that meet a real week')
  await shaping.getByRole('button', { name: 'Keep it the same' }).click()
  await expect(shaping.getByLabel('Suggestion for your next plan')).toContainText("If it's")
  await shaping.getByRole('button', { name: 'Keep for next plan' }).click()

  await expect(shaping).toContainText('2 of 2')
  await shaping.getByRole('button', { name: 'It slipped my mind' }).click()
  await expect(shaping).toContainText("It just doesn't have a trigger yet")
  await shaping.getByRole('button', { name: 'Finish lunch' }).click()
  const suggestion = shaping.getByLabel('Suggestion for your next plan')
  await expect(suggestion).toContainText("When I finish lunch, I'll start my 15-minute walk.")
  await expect(suggestion).toContainText('Prompts/cues (BCT 7.1)')
  await suggestion.getByRole('button', { name: 'Not for me' }).click()

  await expect(page.getByRole('status').filter({ hasText: 'Thanks — saved' }))
    .toContainText('You did 1 of 2. 1 idea kept for your next plan.')
})
