import { expect, test } from '@playwright/test'

test('the dashboard shows routine trends and lets the user adjust the dashboard windows', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.goto('/')

  const baselines = page.getByRole('region', { name: 'Baselines and goals' })
  const records = page.getByRole('region', { name: 'Last 14 days' })
  const calendar = page.getByRole('region', { name: 'Open time, next 14 days' })
  await expect(baselines.getByRole('article', { name: 'Daily steps' })).toBeVisible()
  // Exact: every routine is listed now, and 'Sleep' alone also matches 'Fell asleep at'.
  await expect(records.getByRole('article', { name: 'Daily steps', exact: true })).toBeVisible()
  await expect(records.getByRole('article', { name: 'Main sleep', exact: true })).toBeVisible()
  await expect(calendar.getByRole('img')).toHaveCount(14)

  await calendar.getByRole('group', { name: 'Days ahead' }).getByRole('button', { name: '7d' }).click()
  const sevenDayCalendar = page.getByRole('region', { name: 'Open time, next 7 days' })
  await expect(sevenDayCalendar.getByRole('img')).toHaveCount(7)

  await records.getByRole('group', { name: 'Days of history' }).getByRole('button', { name: '7d' }).click()
  const sevenDayRecords = page.getByRole('region', { name: 'Last 7 days' })
  await expect(sevenDayRecords.getByRole('article', { name: 'Daily steps', exact: true })).toBeVisible()
  await expect(sevenDayRecords.getByRole('article', { name: 'Main sleep', exact: true })).toBeVisible()
})
