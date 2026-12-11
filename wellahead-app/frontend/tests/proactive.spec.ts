import { expect, test, type Page } from '@playwright/test'

// One per routine the demo week threatens: steps, sleep, Active Zone Minutes and the workout.
const ANTICIPATED = 4

async function openLookAhead(page: Page) {
  await page.goto('/')
  await page.getByRole('navigation', { name: 'Views' }).getByRole('link', { name: 'Look ahead' }).click()
  await expect(page.getByRole('heading', { name: 'Look ahead', level: 1 })).toBeVisible()
}

test('a loaded week is explained, questioned, then planned around', async ({ page }) => {
  await openLookAhead(page)
  await page.getByRole('button', { name: 'Look ahead' }).click()

  const ahead = page.getByRole('article').filter({ hasText: 'The days ahead' })
  await expect(ahead).toContainText('booked on an average day')
  // The fixture's heaviest day is booked 8 AM to 7 PM, so only an hour is left before 8 PM. It is
  // keyed by offset from today, so which weekday it lands on depends on when the suite runs —
  // match on the figures, never the weekday.
  await expect(ahead.getByRole('img', { name: /11h 00m booked, 1h 00m open, little room/ })).toBeVisible()

  const anticipations = page.getByRole('article').filter({ hasText: 'What could slip' })
  await expect(anticipations.getByRole('group')).toHaveCount(ANTICIPATED)
  await expect(anticipations).toContainText('leaving 1h open between 8 AM and 8 PM')

  const send = page.getByRole('button', { name: 'Send my view' })
  await expect(send).toBeDisabled()
  await anticipations.getByRole('group').nth(0).getByRole('button', { name: 'Something else' }).click()
  await expect(send).toBeDisabled() // "Something else" needs a few words
  await anticipations.getByLabel('Tell us a little more').fill('Lab runs over most weeks')
  // Every routine at risk is raised, and the plan waits until each has been answered.
  for (let index = 1; index < ANTICIPATED; index++) {
    await anticipations.getByRole('group').nth(index)
      .getByRole('button', { name: 'That could happen' }).click()
  }
  await send.click()

  const plan = page.getByRole('article').filter({ hasText: 'Your plan for the days ahead' })
  const items = plan.getByRole('listitem')
  await expect(items).toHaveCount(2)
  const start = plan.getByRole('button', { name: 'Start this plan' })
  await expect(start).toBeDisabled()

  await items.nth(0).getByRole('button', { name: 'Looks good' }).click()
  await items.nth(1).getByRole('button', { name: 'Looks good' }).click()
  await start.click()
  await expect(plan.getByRole('status')).toContainText('Plan started')
  await expect(plan.getByRole('status')).toContainText('Added 1 event to your demo calendar.')
})

test('disagreeing with every anticipation plans nothing', async ({ page }) => {
  await openLookAhead(page)
  await page.getByRole('button', { name: 'Look ahead' }).click()
  const anticipations = page.getByRole('article').filter({ hasText: 'What could slip' })
  // all() resolves immediately, so wait for the card before reading the groups out of it.
  await expect(anticipations.getByRole('group')).toHaveCount(ANTICIPATED)
  for (const group of await anticipations.getByRole('group').all()) {
    await group.getByRole('button', { name: 'That won’t be a problem' }).click()
  }
  await page.getByRole('button', { name: 'Send my view' }).click()
  await expect(page.getByRole('heading', { name: 'Nothing to plan around' })).toBeVisible()
  await expect(page.getByText('Your plan for the days ahead')).toHaveCount(0)
})

test('feeling unwell exits planning instead of producing a plan', async ({ page }) => {
  await openLookAhead(page)
  await page.getByRole('button', { name: 'Look ahead' }).click()
  const anticipations = page.getByRole('article').filter({ hasText: 'What could slip' })
  // all() resolves immediately, so wait for the card before reading the groups out of it.
  await expect(anticipations.getByRole('group')).toHaveCount(ANTICIPATED)
  for (const group of await anticipations.getByRole('group').all()) {
    await group.getByRole('button', { name: 'I’m not feeling well right now' }).click()
  }
  await page.getByRole('button', { name: 'Send my view' }).click()
  await expect(page.getByRole('heading', { name: 'Let’s pause the routine plan' })).toBeVisible()
  await expect(page.getByText('Your plan for the days ahead')).toHaveCount(0)
})

test('the journey stops when it has no baselines or no calendar', async ({ page }) => {
  await openLookAhead(page)
  await page.getByText('Testing options').click()

  await page.getByLabel('Health data').selectOption('sparse')
  await page.getByRole('button', { name: 'Look ahead' }).click()
  await expect(page.getByRole('heading', { name: 'Not enough history yet to look ahead' })).toBeVisible()

  await page.getByLabel('Health data').selectOption('routine')
  await page.getByLabel('Calendar').selectOption('denied')
  await page.getByRole('button', { name: 'Look again' }).click()
  await expect(page.getByRole('heading', { name: 'Your calendar couldn’t be read' })).toBeVisible()

  await page.getByLabel('Calendar').selectOption('empty')
  await page.getByRole('button', { name: 'Look again' }).click()
  await expect(page.getByRole('heading', { name: 'Your week ahead looks manageable' })).toBeVisible()
})

test('the no-feedback baseline goes straight to a plan', async ({ page }) => {
  await openLookAhead(page)
  await page.getByText('Testing options').click()
  await page.getByLabel('Ask what I think first').uncheck()
  await page.getByRole('button', { name: 'Look ahead' }).click()
  await expect(page.getByText('What could slip')).toHaveCount(0)
  await expect(page.getByText('Your plan for the days ahead')).toBeVisible()
})

test('the window follows the number of days asked for', async ({ page }) => {
  await openLookAhead(page)
  const days = page.getByRole('spinbutton')
  await days.fill('3')
  await page.getByRole('button', { name: 'Look ahead' }).click()
  const ahead = page.getByRole('article').filter({ hasText: 'The days ahead' })
  await expect(ahead.getByRole('img')).toHaveCount(3)

  await days.fill('14')
  await page.getByRole('button', { name: 'Look again' }).click()
  await expect(ahead.getByRole('img')).toHaveCount(14)
})

test('a time that does not fit goes through the schedule feedback loop', async ({ page }) => {
  await openLookAhead(page)
  await page.getByText('Testing options').click()
  await page.getByLabel('Ask what I think first').uncheck()
  await page.getByRole('button', { name: 'Look ahead' }).click()

  const plan = page.getByRole('article').filter({ hasText: 'Your plan for the days ahead' })
  const items = plan.getByRole('listitem')
  await expect(plan.getByRole('button', { name: 'Start this plan' })).toBeDisabled()
  const count = await items.count()
  for (let i = 1; i < count; i++) await items.nth(i).getByRole('button', { name: 'Looks good' }).click()
  await items.nth(0).getByRole('button', { name: 'Doesn’t fit' }).click()
  await plan.getByRole('button', { name: 'Continue' }).click()

  await items.nth(0).getByRole('button', { name: "I'd probably forget at that time" }).click()
  await items.nth(0).getByRole('button', { name: 'Any free time' }).click()
  await plan.getByRole('button', { name: 'Find a new time' }).click()
  await expect(items.nth(0)).toContainText('New time')
  await expect(items.nth(0)).toContainText('Easier on your energy')

  await items.nth(0).getByRole('button', { name: 'Looks good' }).click()
  await plan.getByRole('button', { name: 'Start this plan' }).click()
  await expect(plan.getByRole('status')).toContainText('Plan started')
})

test('Look ahead asks how the previous plan went too', async ({ page }) => {
  await openLookAhead(page)
  await page.getByText('Testing options').click()
  await page.getByLabel('Ask what I think first').uncheck()
  await page.getByRole('button', { name: 'Look ahead' }).click()
  const plan = page.getByRole('article').filter({ hasText: 'Your plan for the days ahead' })
  const marks = plan.getByRole('button', { name: 'Looks good' })
  await expect(marks.first()).toBeVisible()
  for (const mark of await marks.all()) await mark.click()
  await plan.getByRole('button', { name: 'Start this plan' }).click()
  await expect(plan.getByRole('status')).toContainText('Plan started')

  const checkIn = page.getByRole('article').filter({ hasText: 'How did the previous plan go?' })
  await expect(checkIn).toBeVisible()
  const rows = checkIn.getByRole('listitem')
  for (const row of await rows.all()) await row.getByRole('button', { name: 'Did it' }).click()
  await checkIn.getByRole('button', { name: 'Save check-in' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Thanks — saved' })).toBeVisible()
})
