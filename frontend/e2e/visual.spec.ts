import { expect, test } from '@playwright/test';

const STORIES = [
  { id: 'ui-button--primary', name: 'button-primary.png' },
  { id: 'ui-button--secondary', name: 'button-secondary.png' },
  { id: 'ui-button--danger', name: 'button-danger.png' },
  { id: 'ui-button--loading', name: 'button-loading.png' },
  { id: 'ui-button--disabled', name: 'button-disabled.png' },
  { id: 'ui-field--default', name: 'field-default.png' },
  { id: 'ui-field--with-error', name: 'field-error.png' },
  { id: 'ui-field--select', name: 'field-select.png' },
  { id: 'ui-segmented--default', name: 'segmented-default.png' },
  { id: 'ui-segmented--with-disabled-option', name: 'segmented-disabled.png' },
  { id: 'ui-segmented--with-error', name: 'segmented-error.png' },
  { id: 'ui-statusbadge--all-statuses', name: 'statusbadge-all.png' },
];

for (const story of STORIES) {
  test(`visual snapshot: ${story.id}`, async ({ page }) => {
    await page.goto(`/iframe.html?id=${story.id}&viewMode=story`);
    const root = page.locator('#storybook-root');
    await expect(root).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    await expect(root).toHaveScreenshot(story.name);
  });
}
