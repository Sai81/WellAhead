import { expect, test } from '@playwright/test'

test('the check-in charts daily values, busy days, and the numbers behind them', async ({ page }) => {
  await page.goto('/#back-on-track')
  await page.getByRole('button', { name: 'Run check-in' }).click()

  // Each metric shows every day from the start of Your usual, with Your usual as a line.
  const steps = page.getByRole('region', { name: 'Daily steps' })
  const trend = steps.getByRole('group', { name: /Daily steps each day/ })
  await expect(trend).toBeVisible()
  await expect(trend.getByText(/^Your usual/)).toBeVisible()
  const days = trend.locator('.cx-hit')
  expect(await days.count()).toBeGreaterThanOrEqual(21)

  // Hover and keyboard focus both show a day's value; a missing day says so instead of zero.
  await days.last().hover()
  await expect(steps.getByRole('status')).toContainText(/steps|No record/)
  await expect(trend.getByLabel(/No record/).first()).toBeAttached()

  // One table covers every routine, below the row of cards rather than inside one of them.
  await page.getByRole('button', { name: 'Show the numbers' })
    .or(page.getByText('Show the numbers')).first().click()
  const table = page.getByRole('table').first()
  await expect(table).toContainText('Your usual period')
  await expect(table).toContainText('Daily steps')
  await expect(table).toContainText('Resting heart rate')

  // Calendar: booked share, ranked busiest days, and busy time beside each routine. The
  // breakdown is closed by default now, so it has to be opened before any of it is on screen.
  await page.getByText('How this week compares, routine by routine').click()
  await expect(page.getByRole('meter')).toBeVisible()
  const ranked = page.getByRole('region', { name: 'Busiest days, most booked first' }).getByRole('listitem')
  await expect(ranked).toHaveCount(7)
  await expect(page.getByRole('group', { name: 'Busy time each day', exact: true })).toBeVisible()
  await expect(page.getByRole('group', { name: 'Daily steps each day', exact: true })).toBeVisible()
  await expect(page.getByRole('group', { name: 'Main sleep each day', exact: true })).toBeVisible()
})

test('charts fit a phone screen without sideways scrolling', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#back-on-track')
  await page.getByRole('button', { name: 'Run check-in' }).click()
  // The breakdown is behind a disclosure now; open it so its charts are part of the check.
  await page.getByText('How this week compares, routine by routine').click()
  await expect(page.getByRole('heading', { name: 'Busiest days' })).toBeVisible()
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  expect(overflow).toBeLessThanOrEqual(0)
})
