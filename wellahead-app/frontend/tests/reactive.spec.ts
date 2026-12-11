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

  // Every flagged routine asks its own question and all of them have to be answered, so the
  // steps question is driven by hand and the rest take whichever option they list first.
  const questions = page.getByRole('article').filter({ hasText: 'quick question' }).getByRole('group')
  await expect(questions.first()).toBeVisible()
  const steps_q = questions.first()
  await steps_q.getByRole('button', { name: 'Something else' }).click()
  await expect(send).toBeDisabled() // "Something else" needs a few words
  await page.getByLabel('Tell us a little more').fill('Group project all week')
  await steps_q.getByRole('button', { name: 'Mostly sitting or studying' }).click()
  const count = await questions.count()
  for (let index = 1; index < count; index++) {
    await questions.nth(index).getByRole('button').first().click()
  }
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
  await expect(plan.getByRole('status')).toContainText('Added 2 events to your demo calendar.')
  await page.getByRole('navigation', { name: 'Views' }).getByRole('link', { name: 'Dashboard' }).click()
  const scheduled = page.getByRole('region', { name: 'Scheduled by WellAhead' })
  await expect(scheduled.getByRole('listitem')).toHaveCount(2)

  // The chart marks them apart from the student's own events, tall enough to see and hover.
  const chart = page.getByRole('region', { name: /^Open time/ })
  await expect(chart.locator('.chart-legend')).toContainText('Scheduled by WellAhead')
  const added = chart.locator('.stack-slice.cat-fill--wellahead').first()
  expect((await added.boundingBox())!.height).toBeGreaterThanOrEqual(8)
  await added.hover()
  const title = await scheduled.getByRole('listitem').first().locator('strong').innerText()
  await expect(chart.locator('.stack-tip')).toContainText(title)

  // Look ahead draws its own strip, and marks them the same way.
  await page.getByRole('navigation', { name: 'Views' }).getByRole('link', { name: 'Look ahead' }).click()
  await page.getByRole('button', { name: 'Look ahead', exact: true }).click()
  await expect(page.locator('.rx-cal-legend')).toContainText('Scheduled by WellAhead')
  await expect(page.locator('.rx-cal-block.cat-fill--wellahead').first()).toBeVisible()
})

test('feeling unwell exits coaching instead of producing a plan', async ({ page }) => {
  await openCheckIn(page)
  await page.getByRole('button', { name: 'Run check-in' }).click()
  // Each flagged routine offers "Feeling unwell"; answering the first is what exits coaching.
  const questions = page.getByRole('article').filter({ hasText: 'quick question' }).getByRole('group')
  await questions.first().getByRole('button', { name: 'Feeling unwell' }).click()
  const count = await questions.count()
  for (let index = 1; index < count; index++) {
    await questions.nth(index).getByRole('button', { name: 'Feeling unwell' }).click()
  }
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

const WEEKDAY_CHOICE = /^Most (Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)days$/

test('after starting a plan, the next run asks how the previous plan went', async ({ page }) => {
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

  // Demo mode shows the check-in straight away, at the bottom of the page.
  const checkIn = page.getByRole('article').filter({ hasText: 'How did the previous plan go?' })
  await expect(checkIn).toBeVisible()
  const timeline = page.getByRole('region', { name: 'Check-in steps' })
  await expect(timeline.getByRole('article').last()).toContainText('How did the previous plan go?')

  const save = checkIn.getByRole('button', { name: 'Save check-in' })
  await expect(save).toBeDisabled()
  const rows = checkIn.getByRole('listitem')
  await expect(rows.nth(0).getByRole('button', { name: /Did it|Didn’t do it/ })).toHaveCount(2)  // just two choices

  await rows.nth(0).getByRole('button', { name: 'Did it' }).click()
  await rows.nth(0).getByRole('button', { name: 'Keep it the same' }).click()
  await rows.nth(1).getByRole('button', { name: 'Didn’t do it' }).click()
  await expect(checkIn).toContainText('Plans that meet a real week')
  await rows.nth(1).getByRole('button', { name: 'Something else took that time' }).click()
  await expect(rows.nth(1)).toContainText('Does that come up a lot?')
  await expect(save).toBeDisabled()  // the follow-up question still needs an answer
  await expect(rows.nth(1).getByRole('button', { name: 'Just this time' })).toBeVisible()
  await expect(rows.nth(1).getByRole('button', { name: 'Most days' })).toBeVisible()
  await rows.nth(1).getByRole('button', { name: WEEKDAY_CHOICE }).click()
  await save.click()

  // After saving: one idea per answered item, and the answer saved as a preference.
  const next = page.getByRole('article').filter({ hasText: 'Ideas to try next' })
  const moved = next.getByRole('listitem').nth(1)
  await expect(moved).not.toContainText('BCT')  // the technique stays behind the scenes
  await expect(moved).toContainText(/Saved for future plans: prefer not \w+days at midday for walks/)

  // It shows in the profile panel.
  await page.getByLabel('Your profile').click()
  const panel = page.getByRole('region', { name: 'Your preferences' })
  await expect(panel).toContainText('Walks')
  await expect(panel).toContainText(/Prefer not \w+days at midday/)
  await page.getByLabel('Your profile').click()

  const finish = next.getByRole('button', { name: 'Finish check-in' })
  await expect(finish).toBeDisabled()
  await moved.getByRole('button', { name: 'I’ll try this' }).click()
  await expect(moved.getByRole('status').last()).toHaveText('Noted: you’ll try this.')
  await next.getByRole('button', { name: 'Not for me' }).click()  // the done item's idea
  await finish.click()
  await expect(page.getByRole('status').filter({ hasText: 'Thanks — saved' }))
    .toContainText('You did 1 of 2. 1 idea to try.')
})

test('a timing reason is asked about once the plan is confirmed, then saved per activity', async ({ page }) => {
  await openCheckIn(page)
  await page.getByText('Testing options').click()
  await page.getByLabel('Ask clarifying questions').uncheck()
  await page.getByRole('button', { name: 'Run check-in' }).click()

  const plan = page.getByRole('article').filter({ hasText: 'Your 3-day plan' })
  const items = plan.getByRole('listitem')
  await items.nth(0).getByRole('button', { name: 'Doesn’t fit' }).click()
  await items.nth(1).getByRole('button', { name: 'Looks good' }).click()
  await plan.getByRole('button', { name: 'Continue' }).click()

  const asked = items.nth(0)
  // Typing alone is enough: no button needed
  await asked.getByLabel('Or say it in your own words').fill("I don't like to walk during the afternoon")
  await expect(asked.getByRole('button', { name: 'Something else', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await asked.getByRole('button', { name: 'Any free time' }).click()
  await plan.getByRole('button', { name: 'Find a new time' }).click()

  // The question waits until the schedule is confirmed.
  const often = plan.getByRole('region', { name: 'Does any of this come up a lot?' })
  await expect(items.nth(0)).toContainText('New time')
  await expect(often).toHaveCount(0)
  await items.nth(0).getByRole('button', { name: 'Looks good' }).click()
  await plan.getByRole('button', { name: 'Start 3-day plan' }).click()
  await expect(plan.getByRole('status').filter({ hasText: 'Plan started' })).toBeVisible()
  await expect(often).toContainText('won’t work because you said')
  await expect(often.getByRole('button', { name: 'Just this time' })).toHaveAttribute('aria-pressed', 'true')
  await often.getByRole('button', { name: 'Most days' }).click()
  await often.getByRole('button', { name: 'Done' }).click()
  await expect(plan.getByRole('status').filter({ hasText: 'Saved for future plans' }))
    .toContainText('prefer not afternoons for walks')

  await page.getByLabel('Your profile').click()
  const panel = page.getByRole('region', { name: 'Your preferences' })
  await expect(panel).toContainText('Prefer not afternoons')
  await panel.getByRole('button', { name: 'Remove Prefer not afternoons for walks' }).click()
  await expect(panel).toContainText('None yet')
  await panel.getByText('Previous (1)').click()
  await expect(panel).toContainText('Prefer not afternoons for walks → removed')
})
