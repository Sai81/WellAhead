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
  const proceed = plan.getByRole('button', { name: 'Continue' })
  await expect(proceed).toBeDisabled()

  // e) mark each item feasible or not, i) Continue
  await items.nth(0).getByRole('button', { name: 'Looks good' }).click()
  await items.nth(1).getByRole('button', { name: 'Doesn’t fit' }).click()
  await expect(plan).toContainText('Next: a quick question about the time that doesn’t fit.')
  await proceed.click()

  // a) b) COM-B questions about why
  const round = page.getByRole('article').filter({ hasText: 'Why doesn’t this time work?' })
  await expect(round).toContainText('tricky for the 15-minute walk')
  const findTimes = round.getByRole('button', { name: 'Find new times' })
  await expect(findTimes).toBeDisabled()
  await round.getByRole('button', { name: "I'll be too tired then" }).click()
  await expect(round).toContainText('Barrier type: capability')
  await round.getByRole('button', { name: 'Evening' }).click()
  await findTimes.click()

  // c) d) an alternative replaces the item, then k) loop once more
  await expect(round).toContainText('A new time is in your plan above.')
  await expect(items.nth(1)).toContainText('New time')
  await expect(items.nth(1)).toContainText('Barrier addressed: capability')
  await expect(items.nth(1)).toContainText('10-minute walk')
  await items.nth(1).getByRole('button', { name: 'Doesn’t fit' }).click()
  await proceed.click()
  const round2 = page.getByRole('article').filter({ hasText: 'Round 2' })
  await round2.getByRole('button', { name: 'Something else is booked then' }).click()
  await round2.getByRole('button', { name: 'Any free time' }).click()
  await round2.getByRole('button', { name: 'Find new times' }).click()
  await expect(round2).toContainText('A new time is in your plan above.')

  // j) everything feasible: Continue starts the plan
  await items.nth(1).getByRole('button', { name: 'Looks good' }).click()
  await expect(plan).toContainText('Everything works, so Continue starts your 3-day plan.')
  const start = proceed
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
  await plan.getByRole('button', { name: 'Continue' }).click()
  await expect(plan.getByRole('status')).toContainText('Plan started')

  const checkIn = page.getByRole('article').filter({ hasText: 'How did your plan go?' })
  const save = checkIn.getByRole('button', { name: 'Save check-in' })
  await expect(save).toBeDisabled()
  const rows = checkIn.getByRole('listitem')

  // Done items get an optional question; missed items open the barrier question right away.
  await rows.nth(0).getByRole('button', { name: 'Did it' }).click()
  await rows.nth(0).getByRole('button', { name: 'Keep it the same' }).click()
  await rows.nth(1).getByRole('button', { name: 'Didn’t fit after all' }).click()
  await expect(checkIn).toContainText('Plans that meet a real week')
  await rows.nth(1).getByRole('button', { name: 'It slipped my mind' }).click()
  await expect(rows.nth(1)).toContainText("It just doesn't have a trigger yet")
  await expect(save).toBeDisabled()  // the follow-up question still needs an answer
  await rows.nth(1).getByRole('button', { name: 'Finish lunch' }).click()
  await rows.nth(1).getByLabel('Anything else to note? (optional)').fill('Lab ran late')
  await save.click()

  // After saving: one suggestion per answered item, each kept or skipped.
  const next = page.getByRole('article').filter({ hasText: 'For your next plan' })
  const lunch = next.getByLabel('Suggestion: 15-minute walk').filter({ hasText: 'When I finish lunch' })
  await expect(lunch).toContainText("When I finish lunch, I'll start my 15-minute walk.")
  await expect(lunch).toContainText('Prompts/cues (BCT 7.1)')
  const finish = next.getByRole('button', { name: 'Finish check-in' })
  await expect(finish).toBeDisabled()
  await lunch.getByRole('button', { name: 'Keep for next plan' }).click()
  await expect(lunch.getByRole('status')).toHaveText('Kept for your next plan.')
  await next.getByRole('button', { name: 'Not for me' }).click()  // the done item's idea
  await finish.click()

  await expect(page.getByRole('status').filter({ hasText: 'Thanks — saved' }))
    .toContainText('You did 1 of 2. 1 idea kept for your next plan.')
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

  const round = page.getByRole('article').filter({ hasText: 'tricky for the 15-minute walk' })
  await round.getByRole('button', { name: 'Something else', exact: true }).click()
  await round.getByLabel('What gets in the way?').fill("I don't like to walk during the afternoon")
  await round.getByRole('button', { name: 'Any free time' }).click()
  await round.getByRole('button', { name: 'Find new times' }).click()

  await expect(round).toContainText('Remember this for future plans?')
  await expect(round).toContainText('Avoid afternoons')
  await round.getByRole('button', { name: 'Save preference' }).click()
  await expect(round).toContainText('Saved. New plans will follow it.')

  const saved = page.getByRole('region', { name: 'Your timing preferences' })
  await expect(saved).toContainText('Avoid afternoons')
  await saved.getByRole('button', { name: 'Remove Avoid afternoons' }).click()
  await expect(saved).toHaveCount(0)
})
