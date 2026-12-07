import { test, expect } from '@playwright/test';

for (const width of [1440, 390]) {
  test('review a saved story at ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    let status = 'awaiting_review';
    const content = { title: 'The unopened letter', story: 'Why did she keep the letter?\n\nIt was from her sister.',
      qa: { status: 'pass', issues: [] }, hook_qa: { question: 'Why keep the letter?', issue: '' }, source_matches: [] };
    const run = () => ({ id: 'r1', status, step: 'review', draft_version: 1,
      payload: { brief: 'Two sisters', language: 'English', target_words: 900 },
      revisions: [{ version: 1, content }], attempts: [], audit: [] });
    await page.route('**/accounts', route => route.fulfill({ json: [] }));
    await page.route('**/api/story-studio/**', async route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith('/status')) return route.fulfill({ json: { settings: {}, active_index_version: 'idx' } });
      if (path.endsWith('/reviews')) { status = 'approved'; return route.fulfill({ json: run() }); }
      if (path.endsWith('/runs')) return route.fulfill({ json: [run()] });
      return route.fulfill({ json: run() });
    });
    await page.goto('/#/story-studio?run=r1');
    await expect(page.getByRole('heading', { name: 'The unopened letter' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Quality review' })).toHaveCount(0);
    await expect(page.getByText('QA history', { exact: true })).toHaveCount(0);
    await expect(page.getByText("Reader's question", { exact: true })).toHaveCount(0);
    await page.screenshot({ path: '/private/tmp/story-studio-' + width + '.png', fullPage: true });
    await page.getByRole('button', { name: 'Approve draft' }).click();
    await expect(page.getByRole('status').filter({ hasText: 'approved' })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}

test('create a story and request a revision from the reader', async ({ page }) => {
  let version = 1;
  let created = false;
  let revisionNote = '';
  const run = () => ({
    id: 'new-run', status: 'awaiting_review', step: 'review', draft_version: version,
    payload: { brief: 'Two sisters reunite', language: 'English', target_words: 700 },
    revisions: [{ version, content: { title: 'A warmer ending', story: 'The sisters met again.', qa: { status: 'pass', issues: [] } } }],
  });
  await page.route('**/accounts', route => route.fulfill({ json: [] }));
  await page.route('**/api/story-studio/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith('/status')) return route.fulfill({ json: { settings: {}, active_index_version: 'idx' } });
    if (path.endsWith('/reviews')) {
      revisionNote = request.postDataJSON().note;
      expect(request.postDataJSON().draft_version).toBe(1);
      version = 2;
      return route.fulfill({ json: run() });
    }
    if (path.endsWith('/runs') && request.method() === 'POST') {
      expect(request.postDataJSON().brief).toBe('Two sisters reunite');
      created = true;
      return route.fulfill({ status: 202, json: run() });
    }
    if (path.endsWith('/runs')) return route.fulfill({ json: created ? [run()] : [] });
    return route.fulfill({ json: run() });
  });
  await page.goto('/#/story-studio');
  await page.getByRole('textbox', { name: 'Message', exact: true }).fill('Two sisters reunite');
  await page.getByRole('button', { name: 'Writing options' }).click();
  await page.getByLabel('Target words').fill('700');
  await page.getByRole('button', { name: 'Done', exact: true }).click();
  await page.getByRole('button', { name: 'Write story', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'A warmer ending' })).toBeVisible();
  await page.getByRole('textbox', { name: 'Message', exact: true }).fill('Make the ending warmer');
  await page.getByRole('button', { name: 'Send revision' }).click();
  await expect.poll(() => revisionNote).toBe('Make the ending warmer');
});

test('opening checks and repairs stay invisible while writing', async ({ page }) => {
  const run = { id: 'hidden-qa', status: 'running', step: 'opening_qa', draft_version: 0,
    payload: { brief: 'A letter', language: 'English', target_words: 700 }, revisions: [] };
  await page.route('**/accounts', route => route.fulfill({ json: [] }));
  await page.route('**/api/story-studio/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/status')) return route.fulfill({ json: { settings: {}, active_index_version: 'idx' } });
    return route.fulfill({ json: path.endsWith('/runs') ? [run] : run });
  });
  await page.goto('/#/story-studio?run=hidden-qa');
  await expect(page.getByRole('status').filter({ hasText: 'Writing story' })).toBeVisible();
  await expect(page.getByText('opening_qa', { exact: false })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Quality review' })).toHaveCount(0);
});

test('real provider workflow reaches an approved draft', async ({ page }) => {
  test.skip(process.env.STUDIO_REAL_SMOKE !== '1', 'Requires the configured local app and real AI provider');
  test.setTimeout(600000);
  const savedRun = process.env.STUDIO_REAL_SMOKE_RUN;
  await page.goto('http://127.0.0.1:8000/#/story-studio' + (savedRun ? '?run=' + savedRun : ''));
  if (!savedRun) {
  await page.getByRole('textbox', { name: 'Message', exact: true }).fill('A retired teacher sees her former pupil leaving an empty chair at a village gathering. Write an original warm mystery with a convincing explanation and a hopeful ending.');
  await page.getByRole('button', { name: 'Writing options' }).click();
  await page.getByLabel('Target words').fill('700');
  await page.getByRole('button', { name: 'Done', exact: true }).click();
  await page.getByRole('button', { name: 'Write story', exact: true }).click();
  await expect(page).toHaveURL(/run=/);
  }
  let retries = 0;
  await expect.poll(async () => {
    if (await page.getByRole('button', { name: 'Approve draft' }).isEnabled()) return true;
    const retry = page.getByRole('button', { name: 'Retry saved run' });
    if (await retry.isVisible()) {
      if (retries >= 3) throw new Error('Real provider failed after three explicit retries');
      await retry.click();
      retries++;
    }
    return false;
  }, { timeout: 480000, intervals: [2000] }).toBe(true);
  await expect(page.locator('article')).toContainText(/.{100}/);
  await page.screenshot({ path: '/private/tmp/story-studio-real-browser.png', fullPage: true });
  await page.getByRole('button', { name: 'Approve draft' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'approved' })).toBeVisible();
  const address = page.url();
  await page.reload();
  await expect(page.getByRole('status').filter({ hasText: 'approved' })).toBeVisible();
  expect(page.url()).toBe(address);
});

test('correct embedding configuration and retry the failed build', async ({ page }) => {
  let embedding = 'wrong-model';
  let state = 'failed';
  let retried = false;
  await page.route('**/accounts', route => route.fulfill({ json: [{ id: 'ai', name: 'Studio AI', type: 'ai' }] }));
  await page.route('**/api/story-studio/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/settings') && route.request().method() === 'PUT') {
      embedding = route.request().postDataJSON().embedding_model;
      return route.fulfill({ json: { account_id: 'ai', embedding_model: embedding } });
    }
    if (path.endsWith('/index-builds/failed-build/retry')) {
      expect(embedding).toBe('correct-model');
      expect(route.request().postDataJSON().request_id).toBeTruthy();
      retried = true; state = 'queued';
      return route.fulfill({ json: { id: 'failed-build', status: state } });
    }
    if (path.endsWith('/status')) return route.fulfill({ json: {
      settings: { account_id: 'ai', embedding_model: embedding },
      latest_build: { id: 'failed-build', status: state, error: state === 'failed' ? 'Choose a valid model' : null },
    } });
    if (path.endsWith('/runs')) return route.fulfill({ json: [] });
    return route.fulfill({ status: 404, json: { detail: 'Unexpected request' } });
  });
  await page.goto('/#/story-studio');
  await page.getByRole('button', { name: 'AI settings' }).click();
  await page.getByLabel('Multilingual embedding model').fill('correct-model');
  await page.getByRole('button', { name: 'Save settings' }).click();
  await page.getByRole('button', { name: 'Retry index build' }).click();
  await expect.poll(() => retried).toBe(true);
});

test('copy title, content and hook independently', async ({ page }) => {
  const title = 'My husband appeared on the camera three years after his funeral';
  const hook = 'The camera sent an alert at midnight.';
  const story = hook + '\n\nI recognized the coat before I saw his face.';
  const run = { id: 'copy-run', status: 'awaiting_review', step: 'review', draft_version: 1,
    payload: { brief: 'Camera', language: 'English', target_words: 700 },
    revisions: [{ version: 1, content: { title, story, caption: hook } }] };
  await page.route('**/accounts', route => route.fulfill({ json: [] }));
  await page.route('**/api/story-studio/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/status')) return route.fulfill({ json: { settings: {}, active_index_version: 'idx' } });
    return route.fulfill({ json: path.endsWith('/runs') ? [run] : run });
  });
  await page.goto('/#/story-studio?run=copy-run');
  await page.getByRole('button', { name: 'Copy title', exact: true }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(title);
  await page.getByRole('button', { name: 'Copy content', exact: true }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(story);
  const hookPanel = page.getByRole('region', { name: 'Hook', exact: true });
  await expect(hookPanel).toContainText(hook);
  await hookPanel.getByRole('button', { name: 'Copy hook', exact: true }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(hook);
});

for (const viewport of [{ width: 1440, height: 900, path: '/story-studio' },
  { width: 390, height: 700, path: '/story-studio' }, { width: 1440, height: 900, path: '/story-studio/' }]) {
  test(`long story scrolls independently with approval visible at ${viewport.width}${viewport.path.endsWith('/') ? ' with trailing slash' : ''}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    let approved = false;
    const story = 'An unexpected letter.\n\n' + Array.from({ length: 100 }, (_, i) =>
      `Paragraph ${i + 1}. The sisters sat by the window and remembered the years they had spent apart.`).join('\n\n');
    const run = () => ({ id: 'long', status: approved ? 'approved' : 'awaiting_review', step: 'review', draft_version: 1,
      payload: { brief: 'A family letter', language: 'English', target_words: 9000 },
      revisions: [{ version: 1, content: { title: 'The letter at the window', story, caption: 'An unexpected letter.' } }],
      audit: [], attempts: [] });
    await page.route('**/accounts', route => route.fulfill({ json: [] }));
    await page.route('**/api/story-studio/**', route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith('/status')) return route.fulfill({ json: { settings: {}, active_index_version: 'idx' } });
      if (path.endsWith('/reviews')) approved = true;
      return route.fulfill({ json: path.endsWith('/runs') ? [run()] : run() });
    });
    await page.goto('/#' + viewport.path + '?run=long');
    const reader = page.getByRole('region', { name: 'Story conversation', exact: true });
    const approve = page.getByRole('button', { name: 'Approve draft' });
    await expect(reader).toBeVisible();
    await expect(approve).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole('textbox', { name: 'Message', exact: true })).toBeInViewport({ ratio: 1 });
    await expect.poll(() => reader.evaluate(el => el.scrollHeight > el.clientHeight + 1000)).toBe(true);
    await page.screenshot({ path: `/private/tmp/studio-chat-top-${viewport.width}.png`, fullPage: true });
    const before = await approve.boundingBox();
    await reader.evaluate(el => { el.scrollTop = el.scrollHeight; });
    await expect(approve).toBeInViewport({ ratio: 1 });
    expect((await approve.boundingBox())?.y).toBe(before?.y);
    expect(await page.locator('main').evaluate(el => el.scrollHeight <= el.clientHeight + 1)).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: `/private/tmp/studio-chat-${viewport.width}.png`, fullPage: true });
    await approve.click();
    await expect.poll(() => approved).toBe(true);
  });
}

test('composer keeps unsent messages per story and sends Enter but not Shift Enter or IME', async ({ page }) => {
  const requests: string[] = [];
  const requestIds: string[] = [];
  const run = (id: string) => ({ id, status: 'awaiting_review', step: 'review', draft_version: 1,
    payload: { brief: id === 'one' ? 'First family' : 'Second family', language: 'English', target_words: 700 },
    revisions: [{ version: 1, content: { title: id, story: 'The letter arrived.' } }] });
  await page.route('**/accounts', route => route.fulfill({ json: [] }));
  await page.route('**/api/story-studio/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/status')) return route.fulfill({ json: { settings: {}, active_index_version: 'idx' } });
    if (path.endsWith('/reviews')) {
      requests.push(route.request().postDataJSON().note);
      requestIds.push(route.request().postDataJSON().request_id);
      return route.fulfill({ status: 503, json: { detail: 'Temporary interruption' } });
    }
    return route.fulfill({ json: path.endsWith('/runs') ? [run('one'), run('two')] : run(path.split('/').at(-1)!) });
  });
  await page.goto('/#/story-studio?run=one');
  const message = page.getByRole('textbox', { name: 'Message', exact: true });
  await message.fill('Give her a warmer welcome');
  await page.getByRole('button', { name: /Second family/ }).click();
  await expect(message).toHaveValue('');
  await message.fill('Make the second story shorter');
  await page.getByRole('button', { name: /First family/ }).click();
  await expect(message).toHaveValue('Give her a warmer welcome');
  await message.press('Shift+Enter');
  await expect(message).toHaveValue('Give her a warmer welcome\n');
  await message.dispatchEvent('keydown', { key: 'Enter', isComposing: true });
  expect(requests).toEqual([]);
  await message.press('Enter');
  await expect(page.getByRole('alert')).toContainText('Temporary interruption');
  await expect(message).toHaveValue('Give her a warmer welcome\n');
  expect(requests).toEqual(['Give her a warmer welcome']);
  await message.evaluate(element => {
    element.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    element.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
  });
  await expect.poll(() => requests.length).toBe(2);
  await expect(page.getByRole('alert')).toContainText('Temporary interruption');
  expect(requestIds[1]).toBe(requestIds[0]);
  await expect(message).toHaveValue('Give her a warmer welcome\n');
});

test('writing options modal closes with Escape and returns keyboard focus', async ({ page }) => {
  await page.route('**/accounts', route => route.fulfill({ json: [] }));
  await page.route('**/api/story-studio/**', route => route.fulfill({ json:
    new URL(route.request().url()).pathname.endsWith('/status') ? { settings: {}, active_index_version: 'idx' } : [] }));
  await page.goto('/#/story-studio');
  const options = page.getByRole('button', { name: 'Writing options' });
  await options.click();
  await expect(page.getByRole('dialog', { name: 'Writing options' })).toBeVisible();
  await expect(page.getByLabel('Target words')).toHaveValue('3000');
  await page.getByLabel('Language', { exact: true }).fill('Vietnamese');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(options).toBeFocused();
  await options.click();
  await expect(page.getByLabel('Language', { exact: true })).toHaveValue('Vietnamese');
});
