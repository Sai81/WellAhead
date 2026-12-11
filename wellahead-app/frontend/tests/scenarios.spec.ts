import { expect, test, type Page } from '@playwright/test'
import { formatMetric } from '../src/charts'

async function chooseScenario(page: Page, name: string) {
  const picker = page.getByText(/^Synthetic demo data/)
  await picker.click()
  await page.getByLabel('Disruption to show').selectOption({ label: name })
  await expect(picker).toContainText(name)
  await picker.click() // close the menu
}

test('a demo scenario and the usual window carry through every screen', async ({ page }) => {
  await page.goto('/')
  await chooseScenario(page, 'Exam crunch')

  // The dashboard's 7-day usual is the one Back on track compares against.
  const sevenDay = page.waitForResponse((r) => r.url().includes('/baselines?days=7') && r.ok())
  await page.getByRole('group', { name: 'Reference window' }).getByRole('button', { name: '7d' }).click()
  const sleepUsual = (await (await sevenDay).json()).metrics.find((m: { metric: string }) => m.metric === 'sleep').usual
  const dashboardSleep = formatMetric(sleepUsual, 'minutes')
  await expect(page.getByLabel('Your usual Main sleep')).toHaveText(dashboardSleep)

  await page.getByRole('navigation', { name: 'Views' }).getByRole('link', { name: 'Back on track' }).click()
  await expect(page.getByText('Your usual: the average of 7 days')).toBeVisible()
  await page.getByRole('button', { name: 'Run check-in' }).click()

  const sleep = page.getByRole('region', { name: 'Main sleep' })
  await expect(sleep).toContainText('Changed')
  await expect(sleep).toContainText(`vs usual ${dashboardSleep}`)
  await expect(page.getByRole('region', { name: 'Daily steps' })).toContainText('Steady')

  // The new Fitbit measures, each a routine of its own now.
  const asleep = page.getByRole('region', { name: 'Fell asleep' })
  await expect(asleep).toContainText('later')
  // A routine card, not a context measure: it reports the drop as a percentage, like the rest.
  await expect(page.getByRole('region', { name: 'Active Zone Minutes' })).toContainText('lower')

  // The calendar reads like the dashboard's: stacked by category, plus late nights.
  const calendar = page.getByRole('article').filter({ hasText: 'Your calendar, same days' })
  await expect(calendar.getByText('Exams')).toBeVisible()
  await expect(calendar.getByLabel(/booked after 8 PM/).first()).toBeAttached()
  // The late bedtime used to be a footnote inside the sleep question, because bedtime was
  // read-only context and could not ask for itself. It is a routine now, so it asks directly
  // and names both the shift and the usual clock time.
  await expect(page.getByText(/You went to sleep around .*, about .* later than your usual/))
    .toBeVisible()

  // Switching scenario switches the whole app, Back on track included.
  await chooseScenario(page, 'Back-to-back week')
  await page.getByRole('button', { name: 'Run check-in' }).click()
  await expect(page.getByRole('region', { name: 'Daily steps' })).toContainText('Changed')
  await expect(page.getByRole('region', { name: 'Main sleep' })).toContainText('Steady')
})

test('the steady scenario ends quietly and the window choice is remembered', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('group', { name: 'Reference window' }).getByRole('button', { name: '7d' }).click()
  await chooseScenario(page, 'Steady week')
  await page.reload()
  await expect(page.getByRole('group', { name: 'Reference window' }).getByRole('button', { name: '7d' }))
    .toHaveAttribute('aria-pressed', 'true')
  await page.goto('/#back-on-track')
  await page.getByRole('button', { name: 'Run check-in' }).click()
  await expect(page.getByRole('heading', { name: 'Your routine looks steady' })).toBeVisible()
})
