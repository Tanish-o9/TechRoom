/**
 * Playwright Browser E2E Smoke Check for TechRoom Frontend.
 * Verifies home discovery render, navigation, and zero uncaught page errors.
 */
import { chromium } from 'playwright';

const FRONTEND_URL = process.env.TECHROOM_FRONTEND_URL || 'http://127.0.0.1:5173';

async function main() {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  const pageErrors = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await page.goto(FRONTEND_URL, { waitUntil: 'networkidle', timeout: 15000 });
  const title = await page.title();
  if (!title) {
    throw new Error('Expected non-empty page title');
  }
  const bodyText = await page.locator('body').innerText();
  if (!bodyText || bodyText.trim().length < 20) {
    throw new Error('Expected rendered application content');
  }
  if (pageErrors.length > 0) {
    throw new Error(`Uncaught browser page errors: ${pageErrors.join('; ')}`);
  }
  await browser.close();
  console.log('[PASS] Playwright browser smoke check passed:', title);
}

main().catch((err) => {
  console.error('[FAIL] Playwright smoke check:', err);
  process.exit(1);
});
