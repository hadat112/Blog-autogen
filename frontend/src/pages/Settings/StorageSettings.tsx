import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, RefreshCw, ShieldCheck } from 'lucide-react';
import { storage, type CleanupCategory, type CleanupOperation, type CleanupPolicy, type CleanupPreview } from '../../api/storage';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/Card';
import { Input } from '../../components/ui/Input';

const defaults: CleanupPolicy = { older_than_days: 30, keep_newest: 100, max_records: 100,
  max_stored_jobs: 500, max_full_successful_drafts: 100, max_failed_drafts: 50, automatic_retention: false, categories: ['workflow_intermediates'] };
const options: { id: CleanupCategory; label: string; description: string }[] = [
  { id: 'workflow_intermediates', label: 'Dữ liệu tạm', description: 'Chỉ bài đã hoàn tất' },
  { id: 'job_logs', label: 'Log tác vụ', description: 'Giữ kết quả và lịch sử đăng' },
  { id: 'unused_indexes', label: 'Thư viện cũ', description: 'Chỉ bản không còn được dùng' },
  { id: 'old_jobs', label: 'Job vượt giới hạn', description: 'Giữ bài lỗi và job còn cần dùng' },
  { id: 'failed_drafts', label: 'Bài lỗi dư giới hạn', description: 'Xóa bản nháp và tiến trình; không tiếp tục được' },
  { id: 'published_draft_bodies', label: 'Nén bài đã đăng', description: 'Vẫn mở đọc nguyên văn' },
];
const tableNames: Record<string, string> = {
  workflow_recoveries: 'Dữ liệu phục hồi', studio_indexes: 'Thư viện & vector', content_drafts: 'Bài viết & bản nháp',
  jobs: 'Lịch sử tác vụ', articles: 'Bài nguồn', studio_runs: 'Truyện Studio', studio_revisions: 'Phiên bản truyện',
  studio_translations: 'Bản dịch', app_settings: 'Cấu hình & bộ nhớ đệm', studio_attempts: 'Lịch sử dùng AI',
  studio_audit: 'Hoạt động Studio', article_enrichments: 'Phân tích bài nguồn', text_story_compositions: 'Nội dung truyện',
};
const operations: Record<CleanupOperation, string> = {
  clear_intermediates: 'Dọn bản tạm', clear_logs: 'Xóa log', delete_job: 'Xóa job',
  delete_index: 'Xóa thư viện', delete_failed_draft: 'Xóa bài lỗi & tiến trình', compress_body: 'Nén bài · không xóa',
};
const changeNames: Record<string, string> = {
  assembled_copy: 'bản ghép tạm', translated_chunks: 'đoạn dịch tạm', rewritten_chunks: 'đoạn viết lại tạm',
  chunk_list: 'danh sách đoạn tạm', log_entries: 'dòng log', job_record: 'bản ghi job',
  library_version: 'phiên bản thư viện', technique_vectors: 'vector kỹ thuật', source_vectors: 'vector bài nguồn',
  compressed_story: 'bản nội dung được nén',
  failed_draft: 'bản nháp lỗi', failed_content: 'bộ nội dung và đầu vào', recovery_data: 'bộ tiến trình phục hồi', story_composition: 'bản thảo truyện',
  job_input: 'bản sao đầu vào của job', job_outputs: 'bản sao kết quả của job',
};
const retainedNames: Record<string, string> = {
  accounts: 'tài khoản', published_stories: 'bài đã đăng', original_input: 'bài gốc', final_story: 'bản cuối', publication_receipts: 'biên nhận đăng',
  job_record: 'job', job_outputs: 'kết quả', source_articles: 'bài nguồn', active_library: 'thư viện đang dùng',
};
export function bytes(value?: number | null) {
  if (value == null) return '—';
  if (value < 1024) return `${value} B`;
  const unit = Math.min(3, Math.floor(Math.log(value) / Math.log(1024)));
  return `${(value / 1024 ** unit).toFixed(1)} ${['B', 'KB', 'MB', 'GB'][unit]}`;
}
function errorText(error: unknown) {
  const e = error as { response?: { data?: { detail?: unknown; message?: string } } };
  const detail = e.response?.data?.message || e.response?.data?.detail;
  if (typeof detail === 'string') {
    if (detail.includes('Data changed') || detail.includes('Preview expired')) return 'Dữ liệu đã thay đổi hoặc hết hạn. Hãy xem trước lại.';
    if (detail.includes('Backup could not')) return 'Không tạo được bản sao lưu. Chưa dọn dữ liệu; hãy kiểm tra dung lượng đĩa.';
    return detail;
  }
  return 'Không nhận được kết quả. Hãy cập nhật dung lượng trước khi thử lại.';
}

export function StorageSettings({ onBack }: { onBack: () => void }) {
  const cache = useQueryClient();
  const info = useQuery({ queryKey: ['storage-info'], queryFn: storage.info });
  const [draft, setDraft] = useState<CleanupPolicy | null>(null);
  const [preview, setPreview] = useState<CleanupPreview | null>(null);
  const [ageDays, setAgeDays] = useState(1);
  const [confirmed, setConfirmed] = useState(false);
  const [failedConfirmed, setFailedConfirmed] = useState(false);
  const [includeFailed, setIncludeFailed] = useState(false);
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const policy = draft ?? info.data?.policy ?? defaults;
  const hasFailed = preview?.items?.some(item => item.operation === 'delete_failed_draft') ?? false;
  const validAge = Number.isInteger(ageDays) && ageDays >= 0 && ageDays <= 3650;
  const reviewable = !!preview && Array.isArray(preview.items) && preview.items.length === preview.total_records &&
    preview.items.every(item => item.record_id && item.title && operations[item.operation] && Array.isArray(item.changes) && Array.isArray(item.retained)) &&
    preview.categories.every(group => group.records === preview.items.filter(item => item.category === group.category).length);
  const valid = Number.isInteger(policy.older_than_days) && policy.older_than_days >= 7 && policy.older_than_days <= 3650 &&
    Number.isInteger(policy.keep_newest) && policy.keep_newest >= 1 && policy.keep_newest <= 100000 &&
    Number.isInteger(policy.max_records) && policy.max_records >= 1 && policy.max_records <= 500 && policy.categories.length > 0 &&
    Number.isInteger(policy.max_stored_jobs) && policy.max_stored_jobs >= 1 && policy.max_stored_jobs <= 100000 &&
    Number.isInteger(policy.max_full_successful_drafts) && policy.max_full_successful_drafts >= 1 && policy.max_full_successful_drafts <= 100000 &&
    Number.isInteger(policy.max_failed_drafts) && policy.max_failed_drafts >= 0 && policy.max_failed_drafts <= 50;
  function edit(update: Partial<CleanupPolicy>) {
    setDraft({ ...policy, ...update }); setPreview(null); setConfirmed(false); setFailedConfirmed(false); setError(''); setNotice('');
  }
  async function act(action: 'save' | 'preview' | 'age_preview' | 'clean') {
    setPending(action); setError(''); setNotice('');
    try {
      if (action === 'save') {
        await storage.savePolicy(policy); setPreview(null); setConfirmed(false); setFailedConfirmed(false);
        setNotice(policy.automatic_retention ? 'Đã lưu · Tự động đang bật. Chưa dọn dữ liệu trong lần lưu này.' : 'Đã lưu · Tự động đang tắt. Chưa dọn dữ liệu.');
      } else if (action === 'preview') {
        setPreview(null); setConfirmed(false); setFailedConfirmed(false);
        setPreview(await storage.preview(policy));
      } else if (action === 'age_preview') {
        setPreview(null); setConfirmed(false); setFailedConfirmed(false);
        setPreview(await storage.previewByAge(ageDays, includeFailed));
      } else if (preview && confirmed && reviewable && (!hasFailed || failedConfirmed)) {
        const result = await storage.clean(preview.token, hasFailed && failedConfirmed);
        setPreview(null); setConfirmed(false); setFailedConfirmed(false);
        setNotice(`Đã dọn ${result.total_records} mục · khoảng ${bytes(result.estimated_bytes)}. Đã tạo bản sao lưu.`);
        await cache.invalidateQueries({ queryKey: ['database-info'] });
      }
      await info.refetch();
    } catch (e) {
      setError(errorText(e)); setPreview(null); setConfirmed(false); setFailedConfirmed(false);
    } finally { setPending(''); }
  }
  const last = info.data?.last_cleanup;
  const dirty = draft !== null && JSON.stringify(draft) !== JSON.stringify(info.data?.policy);
  const previewPanel = preview && <section aria-label="Xem trước dọn dẹp" className="space-y-4 rounded-lg border border-border-default bg-surface-subtle p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h4 className="font-semibold">{preview.total_records ? `${preview.total_records} mục có thể dọn` : 'Chưa có dữ liệu cần dọn'}</h4>
            {!!preview.total_records && <span className="text-sm tabular-nums">Khoảng {bytes(preview.estimated_bytes)}</span>}
          </div>
          {preview.mode === 'age_only' && <p className="text-xs text-content-secondary">Cũ hơn {preview.older_than_days} ngày · Không áp dụng giới hạn giữ số lượng</p>}
          {reviewable && !!preview.total_records && <ul aria-label="Danh sách sẽ dọn" className="max-h-96 divide-y divide-border-subtle overflow-y-auto rounded-lg border border-border-default bg-surface px-4">
            {preview.items.map(item => <li key={`${item.category}:${item.record_id}`} className="space-y-2 py-4 text-sm">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 flex-1"><p className="break-words font-medium">{item.title}</p><p className="mt-1 text-xs text-content-secondary">#{item.record_id.slice(0, 8)} · {new Date(item.occurred_at).toLocaleDateString('vi-VN')} · ≈ {bytes(item.estimated_bytes)}</p></div>
                <span className={`shrink-0 rounded px-2 py-1 text-xs font-medium ${item.operation === 'delete_job' || item.operation === 'delete_index' || item.operation === 'delete_failed_draft' ? 'bg-status-danger/10 text-status-danger' : 'bg-surface-subtle text-content-primary'}`}>{operations[item.operation]}</span>
              </div>
              <p>{item.changes.filter(change => change.count > 0).map(change => `${change.count} ${changeNames[change.kind] || change.kind}`).join(' · ')}</p>
              <p className="text-xs text-content-secondary">Giữ: {item.retained.map(key => retainedNames[key] || key).join(', ')}.</p>
            </li>)}
          </ul>}
          {!!preview.total_records && !reviewable && <p role="alert" className="text-sm text-status-danger">Chưa tải đủ danh sách cần dọn. Hãy xem trước lại.</p>}
          {!!preview.total_records && reviewable && <>
            <label className="flex items-start gap-3 text-sm"><input type="checkbox" className="mt-1" checked={confirmed} disabled={!!pending} onChange={e => setConfirmed(e.target.checked)} /><span>Đồng ý dọn các mục đã xem</span></label>
            {hasFailed && <label className="flex items-start gap-3 text-sm text-status-danger"><input type="checkbox" className="mt-1" checked={failedConfirmed} disabled={!!pending} onChange={e => setFailedConfirmed(e.target.checked)} /><span>Tôi không cần tiếp tục các bài lỗi trong danh sách.</span></label>}
            <Button disabled={!confirmed || !!pending || hasFailed && !failedConfirmed} onClick={() => act('clean')}>{pending === 'clean' ? 'Đang sao lưu & dọn…' : 'Sao lưu & dọn'}</Button>
          </>}
        </section>;
  return <div className="mx-auto max-w-4xl space-y-5">
    <div className="flex items-center justify-between gap-3">
      <div className="flex items-center gap-3">
        <Button type="button" variant="outline" size="icon" onClick={onBack} disabled={!!pending} title="Về cài đặt"><ArrowLeft size={18} /></Button>
        <h3 className="text-xl font-bold text-content-primary">Dung lượng & dọn dẹp</h3>
      </div>
      <Button variant="ghost" size="icon" disabled={!!pending || info.isFetching} onClick={() => info.refetch()} title="Cập nhật dung lượng"><RefreshCw size={17} /></Button>
    </div>

    <div className="flex items-center gap-2 text-sm text-content-secondary">
      <ShieldCheck size={17} className="shrink-0 text-accent" /><span>Giữ bài đang xử lý · Sao lưu trước khi dọn</span>
    </div>

    <div className="grid grid-cols-2 gap-4 rounded-xl border border-border-default bg-surface px-5 py-4">
      <div><p className="text-sm text-content-secondary">Dữ liệu ứng dụng</p><p className="mt-1 text-2xl font-semibold tabular-nums">{bytes(info.data ? (info.data.size_bytes ?? 0) + info.data.wal_bytes + info.data.checkpoint_bytes : null)}</p></div>
      <div className="border-l border-border-subtle pl-5"><p className="text-sm text-content-secondary">Bản sao lưu</p><p className="mt-1 text-2xl font-semibold tabular-nums">{bytes(info.data?.backup_bytes)}</p></div>
    </div>
    {info.isPending && <p role="status" className="text-sm text-content-secondary">Đang tải dung lượng…</p>}
    {info.isError && <p role="alert" className="text-sm text-status-danger">Không tải được dữ liệu. <button className="underline" onClick={() => info.refetch()}>Thử lại</button></p>}

    <Card>
      <CardHeader className="pb-3"><CardTitle className="text-base">Dọn theo số ngày</CardTitle></CardHeader>
      <CardContent className="space-y-4 px-5 pb-5">
        <p className="text-sm text-content-secondary">Bỏ qua giới hạn số lượng. Giữ bài đang xử lý và dữ liệu đăng bài.</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="min-w-0 flex-1 space-y-2 text-sm font-medium">Dữ liệu cũ hơn (ngày)
            <Input type="number" min={0} max={3650} value={ageDays} disabled={!!pending} onChange={e => { setAgeDays(Number(e.target.value)); setPreview(null); setConfirmed(false); setFailedConfirmed(false); setError(''); setNotice(''); }} />
          </label>
          <Button disabled={!validAge || !!pending || !info.data?.cleanup_available} onClick={() => act('age_preview')}>{pending === 'age_preview' ? 'Đang kiểm tra…' : 'Xem dữ liệu sẽ xóa'}</Button>
        </div>
        <label className="flex items-start gap-3 text-sm"><input type="checkbox" className="mt-1" checked={includeFailed} disabled={!!pending} onChange={e => { setIncludeFailed(e.target.checked); setPreview(null); setConfirmed(false); setFailedConfirmed(false); }} /><span>Bao gồm bài lỗi cũ chưa đăng</span></label>
        {!validAge && <p role="alert" className="text-sm text-status-danger">Nhập số ngày từ 0 đến 3.650.</p>}
        <p className="text-xs text-content-secondary">Tối đa 500 mục mỗi lần; luôn xem danh sách trước khi xác nhận.</p>
        {ageDays === 0 && <p className="text-xs text-content-secondary">0 ngày: xét mọi dữ liệu đủ điều kiện trong các nhóm đã chọn.</p>}
        {preview?.mode === 'age_only' && previewPanel}
      </CardContent>
    </Card>

    <Card>
      <CardHeader className="pb-3"><CardTitle className="text-base">Giới hạn lưu trữ</CardTitle></CardHeader>
      <CardContent className="space-y-5 px-5 pb-5">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="space-y-2 text-sm font-medium">Số job giữ lại<Input type="number" min={1} max={100000} value={policy.max_stored_jobs} disabled={!!pending} onChange={e => edit({ max_stored_jobs: Number(e.target.value) })} /></label>
          <label className="space-y-2 text-sm font-medium">Số bài giữ đầy đủ<Input type="number" min={1} max={100000} value={policy.max_full_successful_drafts} disabled={!!pending} onChange={e => edit({ max_full_successful_drafts: Number(e.target.value) })} /><span className="block text-xs font-normal text-content-secondary">Bài cũ được nén, vẫn đọc được.</span></label>
          <label className="space-y-2 text-sm font-medium">Số bài lỗi giữ lại<Input type="number" min={0} max={50} value={policy.max_failed_drafts} disabled={!!pending} onChange={e => edit({ max_failed_drafts: Number(e.target.value) })} /><span className="block text-xs font-normal text-content-secondary">Tối đa 50 bài lỗi mới nhất.</span></label>
          <label className="space-y-2 text-sm font-medium">Chỉ dọn dữ liệu cũ hơn (ngày)<Input type="number" min={7} max={3650} value={policy.older_than_days} disabled={!!pending} onChange={e => edit({ older_than_days: Number(e.target.value) })} /></label>
        </div>
        <p className="text-xs text-content-secondary">Bài đang chạy, có biên nhận đăng hoặc chưa rõ kết quả luôn được giữ. Bài lỗi dư ngưỡng được xét theo số lượng, không cần chờ đủ ngày.</p>
        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-border-subtle pt-4">
          <label className="flex cursor-pointer items-center gap-3 text-sm font-medium"><input type="checkbox" checked={policy.automatic_retention} disabled={!!pending} onChange={e => edit({ automatic_retention: e.target.checked })} /><span>Tự động áp dụng</span></label>
          <Button disabled={!valid || !!pending || !info.data || !dirty} onClick={() => act('save')}>{pending === 'save' ? 'Đang lưu…' : 'Lưu thay đổi'}</Button>
        </div>
      </CardContent>
    </Card>

    <Card>
      <CardHeader className="pb-3"><CardTitle className="text-base">Dọn theo giới hạn</CardTitle></CardHeader>
      <CardContent className="space-y-4 px-5 pb-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-content-secondary">Xem số lượng và dung lượng trước khi dọn.</p>
          <Button disabled={!valid || !!pending || !info.data?.cleanup_available} onClick={() => act('preview')}>{pending === 'preview' ? 'Đang kiểm tra…' : 'Xem trước'}</Button>
        </div>
        <details className="rounded-lg border border-border-default">
          <summary className="cursor-pointer px-4 py-3 text-sm font-medium">Chọn dữ liệu cần dọn <span className="ml-2 font-normal text-content-secondary">{policy.categories.length} nhóm</span></summary>
          <fieldset disabled={!!pending} className="divide-y divide-border-subtle border-t border-border-subtle px-4">
            <legend className="sr-only">Nhóm dữ liệu</legend>
            {options.map(option => <label key={option.id} className="flex cursor-pointer items-start gap-3 py-3">
              <input type="checkbox" className="mt-1 shrink-0" checked={policy.categories.includes(option.id)} onChange={e => edit({ categories: e.target.checked ? [...policy.categories, option.id] : policy.categories.filter(id => id !== option.id) })} />
              <span className="flex min-w-0 flex-1 flex-wrap items-baseline justify-between gap-x-4 gap-y-1"><span className="text-sm font-medium">{option.label}</span><span className="text-xs text-content-secondary">{option.description}</span></span>
            </label>)}
          </fieldset>
        </details>
        <details className="rounded-lg border border-border-default">
          <summary className="cursor-pointer px-4 py-3 text-sm font-medium">Tùy chọn nâng cao</summary>
          <div className="grid gap-4 border-t border-border-subtle p-4 sm:grid-cols-2">
            <label className="space-y-2 text-sm font-medium">Giữ bản mới nhất mỗi nhóm<Input type="number" min={1} max={100000} value={policy.keep_newest} disabled={!!pending} onChange={e => edit({ keep_newest: Number(e.target.value) })} /><span className="block text-xs font-normal text-content-secondary">Áp dụng cho dữ liệu tạm, log và thư viện cũ.</span></label>
            <label className="space-y-2 text-sm font-medium">Tối đa mỗi lần dọn<Input type="number" min={1} max={500} value={policy.max_records} disabled={!!pending} onChange={e => edit({ max_records: Number(e.target.value) })} /><span className="block text-xs font-normal text-content-secondary">Tổng số mục, gộp tất cả nhóm.</span></label>
          </div>
        </details>
        {!valid && <p role="alert" className="text-sm text-status-danger">Chọn ít nhất một nhóm; số ngày từ 7–3.650, số lượng giữ từ 1–100.000, bài lỗi từ 0–50 và mỗi lần dọn từ 1–500 mục.</p>}
        {info.data && !info.data.cleanup_available && <p className="text-sm text-content-secondary">Chỉ hỗ trợ dọn cơ sở dữ liệu SQLite trên máy.</p>}
        {preview?.mode !== 'age_only' && previewPanel}
      </CardContent>
    </Card>
    {notice && <p role="status" className="text-sm text-status-success">{notice}</p>}
    {error && <p role="alert" className="text-sm text-status-danger">{error}</p>}

    <details className="rounded-lg border border-border-default bg-surface">
      <summary className="cursor-pointer px-5 py-4 text-sm font-medium">Chi tiết dung lượng & bảo vệ dữ liệu</summary>
      <div className="space-y-5 border-t border-border-subtle px-5 py-4 text-sm">
        <div className="space-y-2">
          <p>Giữ bài nguồn, bản cuối, truyện Studio, bản dịch, tài khoản và biên nhận đăng bài.</p>
          <p>Giữ dữ liệu của bài đang chạy và bài chưa rõ kết quả đăng. Bài lỗi chưa đăng chỉ bị xóa khi được chọn; nội dung, đầu vào và tiến trình của bài lỗi sẽ bị xóa cùng nhau. Không dọn checkpoint và bộ nhớ kiểm tra trùng truyện.</p>
          <p>Mỗi lần dọn đều tạo bản sao lưu. Nếu sao lưu lỗi hoặc dữ liệu thay đổi sau khi xem trước, app sẽ dừng dọn. Kết quả xem trước hết hạn sau 10 phút.</p>
          <p>Tự động áp dụng giới hạn job, nén bài đã đăng và giữ tối đa số bài lỗi đã chọn sau khi bật và lưu. Mỗi đợt đều có backup; dữ liệu còn liên quan tới tác vụ khác được bảo vệ.</p>
        </div>
        <dl className="divide-y divide-border-subtle">
          <div className="flex justify-between gap-4 py-2"><dt>Chỗ trống có thể dùng lại</dt><dd className="tabular-nums">{bytes(info.data?.free_bytes)}</dd></div>
          <div className="flex justify-between gap-4 py-2"><dt>Tiến trình truyện được giữ lại</dt><dd className="tabular-nums">{bytes(info.data?.checkpoint_bytes)}</dd></div>
          <div className="flex justify-between gap-4 py-2"><dt>Bản sao lưu</dt><dd>{info.data?.backup_count ?? 0} bản</dd></div>
          {info.data?.tables.filter(row => tableNames[row.name]).map(row => <div key={row.name} className="flex justify-between gap-4 py-2"><dt>{tableNames[row.name]}</dt><dd className="shrink-0 tabular-nums">{bytes(row.size_bytes)}</dd></div>)}
        </dl>
        <p className="text-xs text-content-secondary">Dọn xong, dung lượng file có thể chưa giảm ngay; chỗ trống được tái sử dụng. Bản sao lưu chiếm thêm dung lượng và không tự bị xóa.</p>
        {last && <div className="space-y-2 border-t border-border-subtle pt-4">
          <p className="font-medium">Lần dọn gần nhất</p>
          <p>{new Date(last.completed_at + 'Z').toLocaleString('vi-VN')} · {last.total_records} mục · {bytes(last.estimated_bytes)}</p>
          <p className="break-all text-xs text-content-secondary">Bản sao lưu: {last.backup_path}</p>
          <p className="text-xs text-content-secondary">Dừng app và worker trước khi khôi phục từ bản sao lưu.</p>
        </div>}
      </div>
    </details>
  </div>;
}
