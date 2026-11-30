import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  use: { baseURL: 'http://127.0.0.1:8612', ...devices['Desktop Chrome'] },
  webServer: [
    { command: 'uv run --locked python -m app.dev --test --port 8611', cwd: '../backend',
      url: 'http://127.0.0.1:8611/api/v1/healthz' },
    { command: 'npm run dev -- --port 8612', url: 'http://127.0.0.1:8612',
      env: { VITE_API_TARGET: 'http://127.0.0.1:8611' } },
  ],
})
