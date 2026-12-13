import { test, expect } from '@playwright/test';

for (const width of [1440, 390]) {
  test(`previewed cleanup and retention preferences at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1100 });
    const policy = { older_than_days: 30, keep_newest: 100, max_records: 100,
      max_stored_jobs: 500, max_full_successful_drafts: 100, max_failed_drafts: 50, automatic_retention: false, categories: ['workflow_intermediates'] };
    let cleanCalls = 0;
    let omitDetails = false;
    let savedJobs = 0;
    const categories = ['workflow_intermediates', 'job_logs', 'unused_indexes', 'old_jobs', 'published_draft_bodies'].map(category => ({ category, records: ['workflow_intermediates', 'published_draft_bodies'].includes(category) ? 1 : 0, estimated_bytes: ['workflow_intermediates', 'published_draft_bodies'].includes(category) ? 1024 : 0 }));
    await page.route('**/accounts', r => r.fulfill({ json: [] }));
    await page.route('**/languages', r => r.fulfill({ json: [] }));
    await page.route('**/settings', r => r.fulfill({ json: { ai_request_timeout: 300, translation_chunk_size: 50000, proxy_urls: [] } }));
    await page.route('**/settings/database-info', r => r.fulfill({ json: { size_bytes: 1048576, database: 'test.db', articles: 10, enrichments: 0, jobs: 50, drafts: 20 } }));
    await page.route('**/settings/storage**', r => {
      const path = new URL(r.request().url()).pathname;
      if (path.endsWith('/policy')) {
        savedJobs = r.request().postDataJSON().max_stored_jobs;
        return r.fulfill({ json: r.request().postDataJSON() });
      }
      if (path.endsWith('/preview') || path.endsWith('/preview-by-age')) {
        const byAge = path.endsWith('/preview-by-age');
        if (byAge && r.request().postDataJSON().include_failed) {
          expect(r.request().postDataJSON()).toEqual({ older_than_days: 0, include_failed: true });
          return r.fulfill({ json: { mode: 'age_only', older_than_days: 0, token: 'failed-token', expires_at: '2099-01-01T00:00:00', total_records: 1, estimated_bytes: 4096, requires_failed_confirmation: true,
            categories: [{ category: 'failed_drafts', records: 1, estimated_bytes: 4096 }],
            items: [{ record_id: 'failed-old', category: 'failed_drafts', title: 'Bản nháp lỗi từ tháng trước', operation: 'delete_failed_draft', occurred_at: '2026-10-01T00:00:00Z', estimated_bytes: 4096, changes: [{ kind: 'failed_draft', count: 1 }, { kind: 'recovery_data', count: 1 }], retained: ['source_articles', 'accounts', 'published_stories'] }],
          } });
        }
        if (byAge) expect(r.request().postDataJSON()).toEqual({ older_than_days: 0 });
        else {
        expect(r.request().postDataJSON().max_stored_jobs).toBe(750);
        expect(r.request().postDataJSON().categories).toContain('job_logs');
        }
        return r.fulfill({ json: { mode: byAge ? 'age_only' : 'retention', older_than_days: r.request().postDataJSON().older_than_days, token: 'preview-1', expires_at: '2099-01-01T00:00:00', total_records: 2, estimated_bytes: 2048, categories, items: omitDetails ? undefined : [
          { record_id: 'article-one', category: 'workflow_intermediates', title: 'Bức thư chưa mở', operation: 'clear_intermediates', occurred_at: '2026-10-01T00:00:00Z', estimated_bytes: 1024, changes: [{ kind: 'translated_chunks', count: 4 }], retained: ['original_input', 'final_story', 'publication_receipts'] },
          { record_id: 'article-two', category: 'published_draft_bodies', title: 'Ngày trở về', operation: 'compress_body', occurred_at: '2026-10-02T00:00:00Z', estimated_bytes: 1024, changes: [{ kind: 'compressed_story', count: 1 }], retained: ['final_story'] },
        ] } });
      }
      if (path.endsWith('/cleanup')) {
        cleanCalls++;
        if (r.request().postDataJSON().token === 'failed-token') {
          expect(r.request().postDataJSON()).toEqual({ token: 'failed-token', confirm_failed_deletion: true });
          return r.fulfill({ json: { total_records: 1, estimated_bytes: 4096, categories: [], backup_path: 'test-backup.db', completed_at: '2026-12-09T00:00:00' } });
        }
        omitDetails = true;
        expect(r.request().postDataJSON()).toEqual({ token: 'preview-1' });
        return r.fulfill({ status: 409, json: { detail: 'Data changed since preview. Nothing was cleaned; preview again.' } });
      }
      return r.fulfill({ json: { policy, size_bytes: 1048576, free_bytes: 4096, wal_bytes: 0, checkpoint_bytes: 10000,
        tables: [{ name: 'workflow_recoveries', size_bytes: 4096 }], cleanup_available: true, last_cleanup: null } });
    });
    await page.goto('/#/settings');
    await page.getByRole('button', { name: /Dung lượng & dọn dẹp/ }).click();
    await expect(page.getByText('Giữ bài đang xử lý · Sao lưu trước khi dọn', { exact: true })).toBeVisible();
    await expect(page.getByLabel('Số job giữ lại', { exact: true })).toHaveValue('500');
    await expect(page.getByLabel('Số bài giữ đầy đủ')).toHaveValue('100');
    await expect(page.getByLabel('Số bài lỗi giữ lại')).toHaveValue('50');
    await expect(page.getByRole('button', { name: 'Sao lưu & dọn', exact: true })).toHaveCount(0);
    await expect(page.getByLabel('Giữ bản mới nhất mỗi nhóm')).toBeHidden();
    await expect(page.getByText('Dữ liệu tạm', { exact: true })).toBeHidden();
    await page.getByRole('heading', { name: 'Dung lượng & dọn dẹp' }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: `/private/tmp/storage-compact-top-${width}.png`, fullPage: true });
    await page.getByLabel('Số job giữ lại', { exact: true }).fill('750');
    await page.getByRole('button', { name: 'Lưu thay đổi' }).click();
    await expect.poll(() => savedJobs).toBe(750);
    await expect(page.getByRole('status')).toContainText('Chưa dọn dữ liệu');
    expect(cleanCalls).toBe(0);
    await page.locator('summary').filter({ hasText: 'Chọn dữ liệu cần dọn' }).click();
    await page.getByLabel('Log tác vụ', { exact: false }).check();
    await page.locator('summary').filter({ hasText: 'Chọn dữ liệu cần dọn' }).click();
    await page.getByRole('button', { name: 'Xem trước' }).click();
    await expect(page.getByRole('button', { name: 'Sao lưu & dọn', exact: true })).toBeDisabled();
    const listed = page.getByRole('list', { name: 'Danh sách sẽ dọn' });
    await expect(listed.getByRole('listitem')).toHaveCount(2);
    await expect(listed).toContainText('Bức thư chưa mở');
    await expect(listed).toContainText('4 đoạn dịch tạm');
    await expect(listed).toContainText('Nén bài · không xóa');
    await expect(listed).toContainText('Giữ: bài gốc, bản cuối, biên nhận đăng');
    await page.getByLabel('Đồng ý dọn các mục đã xem', { exact: false }).check();
    await page.getByLabel('Chỉ dọn dữ liệu cũ hơn (ngày)').fill('45');
    await expect(page.getByRole('region', { name: 'Xem trước dọn dẹp' })).toHaveCount(0);
    expect(cleanCalls).toBe(0);
    await page.getByRole('button', { name: 'Xem trước' }).click();
    await page.getByLabel('Đồng ý dọn các mục đã xem', { exact: false }).check();
    await page.screenshot({ path: `/private/tmp/storage-settings-${width}.png`, fullPage: true });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.getByRole('button', { name: 'Sao lưu & dọn', exact: true }).click();
    await expect(page.getByRole('alert')).toContainText('Dữ liệu đã thay đổi');
    await expect(page.getByRole('button', { name: 'Sao lưu & dọn', exact: true })).toHaveCount(0);
    expect(cleanCalls).toBe(1);
    await page.getByRole('button', { name: 'Xem trước' }).click();
    await expect(page.getByRole('alert')).toContainText('Chưa tải đủ danh sách');
    await expect(page.getByRole('button', { name: 'Sao lưu & dọn', exact: true })).toHaveCount(0);
    expect(cleanCalls).toBe(1);
    omitDetails = false;
    await expect(page.getByLabel('Dữ liệu cũ hơn (ngày)', { exact: true })).toHaveValue('1');
    await page.getByLabel('Dữ liệu cũ hơn (ngày)', { exact: true }).fill('0');
    await page.getByRole('button', { name: 'Xem dữ liệu sẽ xóa' }).click();
    const agePreview = page.getByRole('region', { name: 'Xem trước dọn dẹp' });
    await expect(agePreview).toContainText('Cũ hơn 0 ngày');
    await expect(agePreview.getByRole('listitem')).toHaveCount(2);
    await expect(page.getByRole('button', { name: 'Sao lưu & dọn', exact: true })).toBeDisabled();
    await page.getByLabel('Đồng ý dọn các mục đã xem').check();
    await page.screenshot({ path: `/private/tmp/storage-age-preview-${width}.png`, fullPage: true });
    await page.getByLabel('Dữ liệu cũ hơn (ngày)', { exact: true }).fill('2');
    await expect(page.getByRole('region', { name: 'Xem trước dọn dẹp' })).toHaveCount(0);
    expect(cleanCalls).toBe(1);
    await page.getByLabel('Bao gồm bài lỗi cũ chưa đăng').check();
    await page.getByLabel('Dữ liệu cũ hơn (ngày)', { exact: true }).fill('0');
    await page.getByRole('button', { name: 'Xem dữ liệu sẽ xóa' }).click();
    await expect(page.getByRole('list', { name: 'Danh sách sẽ dọn' })).toContainText('Bản nháp lỗi từ tháng trước');
    await expect(page.getByRole('list', { name: 'Danh sách sẽ dọn' })).toContainText('Xóa bài lỗi & tiến trình');
    await page.getByLabel('Đồng ý dọn các mục đã xem').check();
    await expect(page.getByRole('button', { name: 'Sao lưu & dọn', exact: true })).toBeDisabled();
    await page.getByLabel('Tôi không cần tiếp tục các bài lỗi trong danh sách.').check();
    await page.screenshot({ path: `/private/tmp/storage-failed-preview-${width}.png`, fullPage: true });
    await page.getByRole('button', { name: 'Sao lưu & dọn', exact: true }).click();
    await expect(page.getByRole('status')).toContainText('Đã dọn 1 mục');
    expect(cleanCalls).toBe(2);
  });
}
