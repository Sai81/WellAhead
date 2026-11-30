import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

async function startDemo(page: Page, profile: 'A' | 'B' = 'A', consentToReview = true) {
  await page.goto('/')
  await page.getByRole('checkbox', { name: /I confirm that I am 18/ }).check()
  await page.getByRole('button', { name: new RegExp(`Profile ${profile}`) }).click()
  await expect(page.getByRole('heading', { name: 'A moment to check in.' })).toBeVisible()
  await expect(page.getByText('Synthetic demo data', { exact: true })).toBeVisible()
  if (consentToReview) await enableTestModelReview(page)
}

async function enableTestModelReview(page: Page) {
  await page.getByRole('button', { name: 'Settings', exact: true }).click()
  await page.getByRole('checkbox', { name: /model|summaries/i }).check()
  await page.getByRole('button', { name: 'Save my settings' }).click()
  await expect(page.getByText(/Settings saved/)).toBeVisible()
  await page.getByRole('button', { name: 'Overview', exact: true }).click()
}

test('usual-wear clarification produces an inspectable draft and requires explicit approval', async ({ page }) => {
  await startDemo(page, 'A', true)
  await page.getByRole('button', { name: 'Review my activity', exact: true }).click()
  await page.getByRole('button', { name: 'Open evidence', exact: true }).click()
  await expect(page.getByRole('dialog').getByRole('heading', { name: 'Recorded-step comparison' })).toBeVisible()
  await expect(page.getByRole('dialog').getByRole('heading', { name: 'Daily recorded values' })).toBeVisible()
  await expect(page.getByRole('dialog').getByRole('table')).toContainText('Included')
  await page.getByRole('button', { name: 'Close evidence' }).click()
  await page.getByRole('button', { name: 'Usual wear', exact: true }).click()
  await page.reload()
  await page.getByRole('button', { name: 'Activity review', exact: true }).click()
  await page.getByRole('button', { name: 'A busy week', exact: true }).click()
  await page.getByRole('button', { name: 'Choose this habit' }).click()
  await expect(page.getByText('This is a draft. It hasn’t started.')).toBeVisible()
  await page.getByRole('button', { name: 'Approve this three-day plan' }).click()
  await expect(page.getByText('Active', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Approve this three-day plan' })).toHaveCount(0)
})

test('less device wear defers the activity plan without a redundant question', async ({ page }) => {
  await startDemo(page, 'B', true)
  await page.getByRole('button', { name: 'Review my activity', exact: true }).click()
  await page.getByRole('button', { name: 'Less wear', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Let’s hold off on a new plan.' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Choose this habit' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'A busy week', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'My small plan' }).click()
  await expect(page.getByRole('heading', { name: 'No plan selected yet' })).toBeVisible()
})

test('IPv4 loopback browser address can start a profile and answer usual wear', async ({ page, baseURL }) => {
  const address = new URL(baseURL!)
  address.hostname = '127.0.0.1'
  await page.goto(address.toString())
  await page.getByRole('checkbox', { name: /I confirm that I am 18/ }).check()
  await page.getByRole('button', { name: /Profile A/ }).click()
  await expect(page.getByRole('heading', { name: 'A moment to check in.' })).toBeVisible()
  await enableTestModelReview(page)
  await page.getByRole('button', { name: 'Review my activity', exact: true }).click()
  await page.getByRole('button', { name: 'Usual wear', exact: true }).click()
  await expect(page.getByRole('button', { name: 'A busy week', exact: true })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('a provider failure leaves recorded history visible and explains the error', async ({ page }) => {
  await startDemo(page, 'A', true)
  await expect(page.getByRole('table')).toBeVisible()
  const before = await page.getByRole('table').innerText()
  await page.route('**/api/v1/sync', route => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: { code: 'PROVIDER_UNAVAILABLE', message: 'The provider could not be reached. Existing records are unchanged.' } }) }))
  await page.getByRole('button', { name: 'Refresh records' }).click()
  await expect(page.getByRole('alert')).toContainText('Existing records are unchanged')
  await expect(page.getByRole('table')).toHaveText(before, { useInnerText: true })
  await page.getByRole('button', { name: 'Review my activity', exact: true }).click()
  await expect(page.getByText(/Processing: Scripted test model \(no network calls\)/)).toBeVisible()
})

test('fictional past-plan completion and feasibility survive reload', async ({ page }) => {
  await startDemo(page, 'A', false)
  await page.getByRole('button', { name: 'My small plan' }).click()
  await page.getByRole('button', { name: 'Try a fictional past-plan check-in' }).click()
  const firstItem = page.locator('.plan-item').first()
  await firstItem.getByLabel('How did it go?').selectOption('partial')
  await firstItem.getByLabel('How practical was it?').selectOption('2')
  await firstItem.getByRole('button', { name: 'Save check-in' }).click()
  await expect(firstItem.getByText('Saved · Practicality 2/5')).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: 'My small plan' }).click()
  await expect(page.locator('.plan-item').first().getByLabel('How did it go?')).toHaveValue('partial')
  await expect(page.locator('.plan-item').first().getByLabel('How practical was it?')).toHaveValue('2')
})


test('saved preferences affect offers and a new safety concern invalidates the old offer', async ({ page }) => {
  await startDemo(page, 'A', true)
  await page.getByRole('button', { name: 'Settings', exact: true }).click()
  await page.getByLabel('Preferred duration').selectOption('10')
  await page.getByRole('button', { name: 'Save my settings' }).click()
  await expect(page.getByText(/Settings saved/)).toBeVisible()
  await page.getByRole('button', { name: 'Activity review', exact: true }).click()
  await page.getByRole('button', { name: 'Review my activity', exact: true }).click()
  await page.getByRole('button', { name: 'Usual wear', exact: true }).click()
  await page.getByRole('button', { name: 'A busy week', exact: true }).click()
  await expect(page.getByText('10-minute easy walk', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Settings', exact: true }).click()
  await page.getByLabel('Any current general safety concern or activity restriction?').selectOption('present')
  await page.getByRole('button', { name: 'Save my settings' }).click()
  await expect(page.getByText(/Settings saved/)).toBeVisible()
  await page.getByRole('button', { name: 'Activity review', exact: true }).click()
  await page.getByRole('button', { name: 'Choose this habit' }).click()
  await expect(page.getByRole('alert')).toContainText('Settings changed')
  await page.getByRole('button', { name: 'My small plan' }).click()
  await expect(page.getByRole('heading', { name: 'No plan selected yet' })).toBeVisible()
  await page.getByRole('button', { name: 'Overview', exact: true }).click()
  await page.getByRole('button', { name: 'Review my activity', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Let’s hold off on a new plan.' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Choose this habit' })).toHaveCount(0)
})


test('local Ollama configuration explains local processing and leaves consent off', async ({ page }) => {
  // Only the displayed configuration is mocked. This journey makes no model calls.
  for (const path of ['**/api/v1/session', '**/api/v1/demo/session']) {
    await page.route(path, async route => {
      const response = await route.fetch()
      const data = await response.json()
      await route.fulfill({ response, json: { ...data, capabilities: { ...data.capabilities, test_model: false, model_backend: 'ollama', model_name: 'qwen2.5:7b', model_location: 'local', model_configured: true } } })
    })
  }
  await startDemo(page, 'A', false)
  await page.getByRole('button', { name: 'Settings', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Local model processing', exact: true })).toBeVisible()
  await expect(page.getByText('Local model:', { exact: true })).toBeVisible()
  await expect(page.getByText(/qwen2.5:7b · Ollama/)).toBeVisible()
  await expect(page.getByText(/only to local Ollama on this computer/)).toBeVisible()
  await expect(page.getByRole('checkbox', { name: 'Use the local Qwen model', exact: true })).not.toBeChecked()
  await expect(page.getByRole('checkbox', { name: /I consent to external model processing/ })).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'External model processing', exact: true })).toHaveCount(0)
})


for (const fallback of [
  { code: 'MODEL_RESOURCE_LIMIT', message: 'The local model was not loaded because this computer did not pass the resource check. Activity decisions are paused; recorded history and saved evidence remain available.' },
  { code: 'MODEL_BUSY', message: 'The model is already handling a request. This review was not added to a queue, and no questions or plan offers were generated. You can try the review again.' },
]) {
  test(`${fallback.code} explains that model decisions are paused`, async ({ page }) => {
    await startDemo(page, 'A', false)
    // Fully intercept assessment creation: this test cannot invoke a model.
    await page.route('**/api/v1/assessments', route => route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        id: 'offline-fallback-example', revision: 1, comparison: {},
        decision: { status: 'defer', reason_code: 'MODEL_UNAVAILABLE', evidence_ids: [], guidance_ids: [] },
        question: null, candidates: [], explanation: 'Your recorded activity and saved evidence remain available.',
        processing_mode: 'model_unavailable', decision_source: 'unavailable',
        model_metrics: { error_code: fallback.code, fallback: true, request_count: 0 },
      }),
    }))
    await page.getByRole('button', { name: 'Review my activity', exact: true }).click()
    await expect(page.locator('.processing-note')).toContainText(fallback.message)
    await expect(page.locator('.processing-note')).not.toContainText('its output was invalid')
    await expect(page.getByRole('heading', { name: 'Model review is unavailable.' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Try review again', exact: true })).toBeVisible()
  })
}


test('Gemini configuration identifies cloud processing and requires explicit external consent', async ({ page }) => {
  // Configuration display only; assessment creation and model inference are never requested.
  for (const path of ['**/api/v1/session', '**/api/v1/demo/session']) {
    await page.route(path, async route => {
      const response = await route.fetch()
      const data = await response.json()
      await route.fulfill({ response, json: { ...data, capabilities: { ...data.capabilities, test_model: false, model_backend: 'gemini', model_name: 'gemini-test-model', model_location: 'external', model_configured: true } } })
    })
  }
  await startDemo(page, 'A', false)
  await page.getByRole('button', { name: 'Settings', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'External model processing', exact: true })).toBeVisible()
  await expect(page.getByText(/gemini-test-model · Google Gemini/)).toBeVisible()
  await expect(page.getByText(/to an external provider/)).toBeVisible()
  await expect(page.getByRole('checkbox', { name: 'I consent to external model processing of these minimized summaries.', exact: true })).not.toBeChecked()
  await expect(page.getByRole('checkbox', { name: 'Use the local Qwen model', exact: true })).toHaveCount(0)
  await expect(page.locator('.model-configuration')).not.toContainText('OpenAI')
})


for (const state of [
  { reason: 'MODEL_DISABLED', mode: 'model_disabled', heading: 'Activity review needs a model.', action: 'Review model setup' },
  { reason: 'MODEL_CONSENT_REQUIRED', mode: 'model_consent_required', heading: 'Choose whether to enable model review.', action: 'Review model consent' },
  { reason: 'MODEL_UNAVAILABLE', mode: 'model_unavailable', heading: 'Model review is unavailable.', action: 'Review my settings' },
]) {
  test(`${state.reason} keeps decisions paused and retries only on request`, async ({ page }) => {
    await startDemo(page, 'A', false)
    let reviews = 0
    await page.route('**/api/v1/assessments', route => {
      reviews += 1
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
        id: `unavailable-review-${reviews}`, revision: 1, comparison: {},
        decision: { status: 'defer', reason_code: state.reason, evidence_ids: [], guidance_ids: [] },
        question: null, candidates: [], explanation: 'Recorded history and saved evidence remain available while model decisions are paused.',
        processing_mode: state.mode, decision_source: 'unavailable',
      }) })
    })
    await page.getByRole('button', { name: 'Review my activity', exact: true }).click()
    await expect(page.getByRole('heading', { name: state.heading, exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: state.action, exact: true })).toBeVisible()
    await expect(page.locator('.answer-option')).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Choose this habit' })).toHaveCount(0)
    await expect(page.locator('.processing-note')).toContainText('No model decision available')
    expect(reviews).toBe(1)
    await page.getByRole('button', { name: 'Try review again', exact: true }).click()
    await expect(page.getByRole('heading', { name: state.heading, exact: true })).toBeVisible()
    expect(reviews).toBe(2)
  })
}

test('the interface displays the question selected by the model without imposing wear-first order', async ({ page }) => {
  await startDemo(page, 'A', false)
  await page.route('**/api/v1/assessments', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      id: 'model-chosen-question', revision: 1, comparison: {},
      decision: { status: 'question', question_id: 'practical_barrier', reason_code: 'PRACTICAL_CONTEXT_UNRESOLVED', evidence_ids: [], guidance_ids: [] },
      question: { id: 'practical_barrier', text: 'What would make a small movement habit practical this week?', options: [{ value: 'busy_week', label: 'A busy week' }] },
      candidates: [], explanation: 'The model selected a practical-context question using confirmed facts.',
      processing_mode: 'fake_model', decision_source: 'model',
    }),
  }))
  await page.getByRole('button', { name: 'Review my activity', exact: true }).click()
  await expect(page.getByRole('button', { name: 'A busy week', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Usual wear', exact: true })).toHaveCount(0)
  await expect(page.locator('.processing-note')).toContainText('Scripted test model (no network calls)')
})
