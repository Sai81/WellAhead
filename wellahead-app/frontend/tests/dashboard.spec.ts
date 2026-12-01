import { expect, test } from '@playwright/test'
import { offsetDate } from '../src/api'

test('the dashboard shows a compact preview and keeps full history and same-day calendar reads available', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.goto('/')

  const baselines = page.getByRole('region', { name: 'Baselines and goals' })
  const records = page.getByRole('region', { name: 'Recent records' })
  const calendar = page.getByRole('region', { name: 'Calendar availability' })
  await expect(baselines.getByRole('article', { name: 'Daily steps' })).toBeVisible()
  await expect(records.getByRole('row')).toHaveCount(5)
  await expect(calendar.getByRole('listitem')).toHaveCount(2)
  for (const section of [baselines, records, calendar]) {
    await expect(section).toBeInViewport({ ratio: 1 })
  }

  await records.getByRole('button', { name: 'View all 21 days' }).click()
  const history = records.getByRole('region', { name: 'Daily record history' })
  await expect(history.getByRole('row')).toHaveCount(22)
  expect(await history.evaluate(element => element.scrollHeight > element.clientHeight)).toBe(true)
  await records.getByRole('button', { name: 'Hide history' }).click()
  await expect(records.getByRole('row')).toHaveCount(5)

  const tomorrow = offsetDate(await calendar.getByLabel('Start date').inputValue(), 1)
  await calendar.getByLabel('Start date').fill(tomorrow)
  await calendar.getByLabel('End date').fill(tomorrow)
  const calendarRead = page.waitForResponse(response => {
    const url = new URL(response.url())
    return url.pathname === '/api/v1/calendar/busy' && url.searchParams.get('start_date') === tomorrow
      && url.searchParams.get('end_date') === offsetDate(tomorrow, 1)
  })
  await calendar.getByRole('button', { name: 'Read calendar' }).click()
  expect((await calendarRead).ok()).toBe(true)
  await expect(calendar.getByRole('listitem')).toHaveCount(2)
})
