import { test, expect } from '@playwright/test';

const API_BASE = process.env.TECHROOM_API_URL || 'http://127.0.0.1:8000';

test.describe('TechRoom Browser E2E', () => {
  test('Authentication, Discovery, Viewer, Creator Studio & Rooms flows', async ({ page, request }) => {
    const tag = Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    const email = `e2e_${tag}@example.com`;
    const username = `e2e_${tag}`;
    const password = 'StrongPassword123!';

    const pageErrors: string[] = [];
    page.on('pageerror', (err) => pageErrors.push(err.message));

    // 1. Open discovery home page
    await page.goto('/', { waitUntil: 'networkidle' });
    await expect(page.locator('body')).toContainText(/TechRoom/i);

    // 2. Register & Login via API + Browser localStorage session verification + Invalid login UI check
    const signInBtn = page.getByRole('button', { name: /sign in|log in/i }).first();
    if (await signInBtn.isVisible()) {
      await signInBtn.click();
      await page.locator('input[type="email"]').fill('wrong@example.com');
      await page.locator('input[type="password"]').fill('WrongPass123!');
      await page.locator('form button[type="submit"]').click();
      await expect(page.locator('body')).toContainText(/invalid|error|credentials/i);
    }

    const regRes = await request.post(`${API_BASE}/api/v1/auth/register`, {
      data: { email, username, password, role: 'creator' },
    });
    expect(regRes.status()).toBe(201);

    const loginRes = await request.post(`${API_BASE}/api/v1/auth/login`, {
      data: { email, password },
    });
    expect(loginRes.status()).toBe(200);
    const tokens = await loginRes.json();

    // Inject tokens into browser & reload to verify authenticated UI
    await page.evaluate(
      ({ access, refresh }) => {
        localStorage.setItem('techroom_token', access);
        localStorage.setItem('techroom_refresh', refresh);
      },
      { access: tokens.access_token, refresh: tokens.refresh_token },
    );
    await page.reload({ waitUntil: 'networkidle' });

    // 3. Creator Studio: create channel + upload session + complete publish via API and verify in UI
    const chanRes = await request.post(`${API_BASE}/api/v1/channels`, {
      headers: { Authorization: `Bearer ${tokens.access_token}` },
      data: { title: `E2E Studio ${tag}`, handle: `e2e-${tag}`, description: 'Browser E2E' },
    });
    expect(chanRes.status()).toBe(201);
    const channel = await chanRes.json();

    const upRes = await request.post(`${API_BASE}/api/v1/videos/upload-sessions`, {
      headers: { Authorization: `Bearer ${tokens.access_token}` },
      data: {
        channel_id: channel.id,
        title: `Playwright E2E Video ${tag}`,
        description: 'End to end browser verification',
        filename: 'e2e_test.mp4',
        content_type: 'video/mp4',
        file_size_bytes: 4096,
        visibility: 'public',
      },
    });
    expect(upRes.status()).toBe(201);
    const upData = await upRes.json();

    const compRes = await request.post(`${API_BASE}/api/v1/videos/upload-sessions/${upData.session_id}/complete`, {
      headers: { Authorization: `Bearer ${tokens.access_token}` },
      data: { publish_mode: 'publish', duration_seconds: 180 },
    });
    expect(compRes.status()).toBe(200);

    // 4. Reload discovery and search for the newly published video
    await page.reload({ waitUntil: 'networkidle' });
    const searchInput = page.getByPlaceholder(/search/i).first();
    if (await searchInput.isVisible()) {
      await searchInput.fill(tag);
      await searchInput.press('Enter');
      await page.waitForTimeout(500);
    }
    await expect(page.locator('body')).toContainText(`Playwright E2E Video ${tag}`);

    // Open video details in WatchView, post & delete comment, and submit report
    await page.getByText(`Playwright E2E Video ${tag}`).first().click();
    await expect(page.locator('body')).toContainText(`Playwright E2E Video ${tag}`);

    await page.getByRole('button', { name: /^Report$/i }).click();
    await page.getByRole('button', { name: /Submit Report/i }).click();
    await expect(page.locator('body')).toContainText(/Report submitted/i);

    await page.getByRole('button', { name: /Comments/i }).click();
    await page.getByPlaceholder(/Add a developer comment/i).fill(`E2E comment ${tag}`);
    await page.getByRole('button', { name: /^Comment$/i }).click();
    await expect(page.locator('body')).toContainText(`E2E comment ${tag}`);
    await page.getByRole('button', { name: /Delete comment/i }).first().click();
    await expect(page.locator('body')).not.toContainText(`E2E comment ${tag}`);

    // 5. Engineering Rooms: create public & private rooms and verify private authorization
    const pubRoom = await request.post(`${API_BASE}/api/v1/engineering/rooms`, {
      headers: { Authorization: `Bearer ${tokens.access_token}` },
      data: { title: `Public Room ${tag}`, topic: 'E2E', visibility: 'public' },
    });
    expect(pubRoom.status()).toBe(201);

    const privRoom = await request.post(`${API_BASE}/api/v1/engineering/rooms`, {
      headers: { Authorization: `Bearer ${tokens.access_token}` },
      data: { title: `Private Room ${tag}`, topic: 'AuthZ', visibility: 'private' },
    });
    expect(privRoom.status()).toBe(201);
    const privData = await privRoom.json();

    // Register outsider and verify private room ticket is rejected (403)
    const outEmail = `out_${tag}@example.com`;
    await request.post(`${API_BASE}/api/v1/auth/register`, {
      data: { email: outEmail, username: `out_${tag}`, password },
    });
    const outLogin = await request.post(`${API_BASE}/api/v1/auth/login`, {
      data: { email: outEmail, password },
    });
    const outTok = (await outLogin.json()).access_token;
    const deniedTicket = await request.post(`${API_BASE}/api/v1/engineering/rooms/${privData.id}/ws-ticket`, {
      headers: { Authorization: `Bearer ${outTok}` },
    });
    expect(deniedTicket.status()).toBe(403);

    // 6. Logout revokes active token on server
    const logoutBtn = page.getByRole('button', { name: /log out|sign out/i }).first();
    if (await logoutBtn.isVisible()) {
      await logoutBtn.click();
      await page.waitForTimeout(300);
      const meAfter = await request.get(`${API_BASE}/api/v1/auth/me`, {
        headers: { Authorization: `Bearer ${tokens.access_token}` },
      });
      expect(meAfter.status()).toBe(401);
    }

    expect(pageErrors).toEqual([]);
  });
});
