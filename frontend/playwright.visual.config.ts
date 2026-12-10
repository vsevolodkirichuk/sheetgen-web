import { defineConfig } from '@playwright/test';

const port = 6007;

export default defineConfig({
  testDir: './e2e',
  testMatch: /visual\.spec\.ts/,
  snapshotPathTemplate: '{testDir}/__screenshots__/{arg}{ext}',
  timeout: 20_000,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 640, height: 320 },
  },
  expect: {
    toHaveScreenshot: {
      animations: 'disabled',
      maxDiffPixelRatio: 0.02,
    },
  },
  webServer: {
    command: `python3 -m http.server ${port} --directory storybook-static`,
    url: `http://127.0.0.1:${port}/index.json`,
    reuseExistingServer: !process.env.CI,
    timeout: 15_000,
  },
});
