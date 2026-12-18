import { expect, test } from '@playwright/test'

test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })

test('phone metric cards remain readable and the next metric and navigation are reachable', async ({ page }) => {
  await page.goto('/')
  const baselines = page.getByRole('region', { name: 'Baselines', exact: true })
  await expect(baselines.getByRole('article', { name: 'Daily steps' })).toBeVisible()
  const sizes = await baselines.evaluate(element => ({
    viewport: element.clientWidth,
    content: element.scrollWidth,
    card: element.firstElementChild!.getBoundingClientRect().width,
  }))
  expect(sizes.card).toBeGreaterThan(sizes.viewport * .75)
  expect(sizes.content).toBeGreaterThan(sizes.viewport)

  const sleep = baselines.getByRole('article', { name: 'Main sleep' })
  await sleep.getByRole('spinbutton').scrollIntoViewIfNeeded()
  await expect(sleep.getByRole('spinbutton')).toBeInViewport()

  await page.getByLabel('Your profile').tap()
  await expect(page.getByRole('heading', { name: 'Your preferences' })).toBeVisible()
  await page.getByLabel('Your profile').tap()

  const nav = page.getByRole('navigation', { name: 'Views' })
  await nav.getByRole('link', { name: 'Look ahead' }).tap()
  await page.getByRole('button', { name: 'Look ahead', exact: true }).tap()
  const feedback = page.getByRole('article').filter({ hasText: 'What could slip' })
  const choice = feedback.getByRole('button', { name: 'That could happen' }).first()
  await expect(choice).toBeVisible()
  expect((await choice.boundingBox())!.height).toBeGreaterThanOrEqual(44)
  await choice.tap()
  await expect(choice).toHaveAttribute('aria-pressed', 'true')
  await expect(nav.getByRole('link', { name: 'Look ahead' })).toHaveAttribute('aria-current', 'page')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)

  await nav.getByRole('link', { name: 'Back on track' }).tap()
  await page.getByRole('button', { name: 'Run check-in' }).tap()
  await page.getByText('Show the numbers').first().tap()
  await expect(page.getByRole('table').first()).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await page.getByText('How this week compares, routine by routine').tap()
  await expect(page.getByRole('meter')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})
