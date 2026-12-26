import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  testMatch: '*.spec.ts',
  timeout: 45000,
  expect: { timeout: 10000 },
  workers: 2,
  use: {
    baseURL: 'http://127.0.0.1:46721',
    screenshot: 'only-on-failure',
    ...(process.env.CHROME_PATH ? { launchOptions: { executablePath: process.env.CHROME_PATH } } : {}),
  },
  webServer: {
    command: 'npm exec vite -- preview --host 127.0.0.1 --port 46721 --strictPort',
    url: 'http://127.0.0.1:46721',
    timeout: 60000,
  },
})
