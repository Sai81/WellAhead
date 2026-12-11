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
})

test('feeling unwell exits coaching instead of producing a plan', async ({ page }) => {
  await openCheckIn(page)
  await page.getByRole('button', { name: 'Run check-in' }).click()
  // Each flagged routine offers "Felt unwell"; answering the first is what exits coaching.
  const questions = page.getByRole('article').filter({ hasText: 'quick question' }).getByRole('group')
  await questions.first().getByRole('button', { name: 'Felt unwell' }).click()
  const count = await questions.count()
  for (let index = 1; index < count; index++) {
    await questions.nth(index).getByRole('button', { name: 'Felt unwell' }).click()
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
  await expect(rows.nth(0).getByRole('button', { name: /Did it|Didn’t do it/ })).toHaveCount(2)  // just two choices

  // Done items get an optional question; missed items open the barrier question right away.
  await rows.nth(0).getByRole('button', { name: 'Did it' }).click()
  await rows.nth(0).getByRole('button', { name: 'Keep it the same' }).click()
  await rows.nth(1).getByRole('button', { name: 'Didn’t do it' }).click()
  await expect(checkIn).toContainText('Plans that meet a real week')
  await expect(rows.nth(1).getByRole('button', { name: 'It slipped my mind' })).toHaveCount(0)
  await rows.nth(1).getByRole('button', { name: 'Something else took that time' }).click()
  await expect(save).toBeDisabled()  // the follow-up question still needs an answer
  await rows.nth(1).getByRole('button', { name: 'Usually' }).click()
  await rows.nth(1).getByLabel('Anything else to note? (optional)').fill('Lab ran late')
  await save.click()

  // After saving: one suggestion per answered item, each kept or skipped.
  const next = page.getByRole('article').filter({ hasText: 'Ideas to try next' })
  const moved = next.getByRole('listitem').nth(1)
  await expect(moved).not.toContainText('BCT')  // the technique stays behind the scenes
  // A time that usually gets taken becomes a preference the next plan will follow.
  await expect(moved.getByRole('group', { name: 'Remember for future plans' })).toContainText('Remember avoid')
  await moved.getByRole('button', { name: 'Save' }).click()
  await expect(moved.getByRole('status').first()).toHaveText('Saved. Future plans will use this.')
  await expect(page.getByRole('region', { name: /timing preferences/i }).or(page.getByText(/Avoid (mornings|middays|afternoons|evenings)/).first())).toBeVisible()
  const finish = next.getByRole('button', { name: 'Finish check-in' })
  await expect(finish).toBeDisabled()
  await moved.getByRole('button', { name: 'I’ll try this' }).click()
  await expect(moved.getByRole('status').last()).toHaveText('Noted: you’ll try this.')
  await next.getByRole('button', { name: 'Not for me' }).click()  // the done item's idea
  await finish.click()

  await expect(page.getByRole('status').filter({ hasText: 'Thanks — saved' }))
    .toContainText('You did 1 of 2. 1 idea to try.')
})

test('a typed reason can be saved as a timing preference that shapes plans', async ({ page }) => {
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
  const remember = plan.getByRole('group', { name: 'Remember for future plans' })
  await expect(items.nth(0)).toContainText('New time')
  await expect(remember).toHaveCount(0)
  await items.nth(0).getByRole('button', { name: 'Looks good' }).click()
  await plan.getByRole('button', { name: 'Start 3-day plan' }).click()
  await expect(plan.getByRole('status').filter({ hasText: 'Plan started' })).toBeVisible()
  await expect(remember).toContainText('Remember avoid afternoons for future plans?')
  await remember.getByRole('button', { name: 'Save' }).click()
  await expect(remember).toHaveCount(0)

  const saved = page.getByRole('region', { name: 'Your timing preferences' })
  await expect(saved).toContainText('Avoid afternoons')
  await saved.getByRole('button', { name: 'Remove Avoid afternoons' }).click()
  await expect(saved).toHaveCount(0)
})
