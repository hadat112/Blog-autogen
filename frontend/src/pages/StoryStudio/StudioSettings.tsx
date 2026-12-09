import { useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { studio } from '../../api/storyStudio';
import { getAccounts } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Input } from '../../components/ui/Input';
import { Select } from '../../components/ui/Select';

export function StudioSettings() {
  const cache = useQueryClient();
  const [account, setAccount] = useState<string>();
  const [embeddingAccount, setEmbeddingAccount] = useState<string>();
  const [embedding, setEmbedding] = useState<string>();
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [allowRebuild, setAllowRebuild] = useState(false);
  const request = useRef<{ signature: string; id: string } | undefined>(undefined);
  const status = useQuery({ queryKey: ['studio-status'], queryFn: studio.status, refetchInterval: 3000 });
  const accounts = useQuery({ queryKey: ['accounts'], queryFn: () => getAccounts().then(r => r.data) });
  const config = status.data?.settings;
  const writer = account ?? config?.account_id ?? '';
  const embedAccount = embeddingAccount ?? config?.embedding_account_id ?? writer;
  const model = (embedding ?? config?.embedding_model ?? '').trim();
  const active = status.data?.active_index;
  const job = status.data?.latest_build;
  const running = ['queued', 'running'].includes(job?.status || '');
  const sameTarget = job?.embedding_model === model && job?.embedding_account_id === embedAccount;
  const resumable = job?.status === 'failed' && sameTarget && job.source_index_version === status.data?.active_index_version;
  const valid = !!writer && !!embedAccount && !!model;
  const progress = job?.progress;
  const percent = progress?.total_vectors ? Math.min(100, Math.round((progress.completed_vectors || 0) * 100 / progress.total_vectors)) : 0;
  async function perform(action: () => Promise<unknown>) {
    setPending(true); setError(''); setNotice('');
    try { await action(); await cache.invalidateQueries({ queryKey: ['studio-status'] }); }
    catch (e) {
      const response = e as { response?: { data?: { message?: string; detail?: string } } };
      const message = response.response?.data?.message || response.response?.data?.detail;
      setError(typeof message === 'string' ? message : 'Check the account and model, then try again.');
    } finally { setPending(false); }
  }
  async function save() { await studio.configure(writer, model, embedAccount); }
  async function prepare(mode: 'auto' | 'rebuild' = 'auto') {
    await save();
    const target = { mode, embedding_account_id: embedAccount, embedding_model: model, source_index_version: status.data?.active_index_version };
    const signature = JSON.stringify(target);
    if (request.current?.signature !== signature) request.current = { signature, id: crypto.randomUUID() };
    const result = await studio.build(request.current.id, target);
    request.current = undefined;
    setNotice(result.data.status === 'completed' ? 'Your library is already ready. No AI calls were needed.' : 'Library preparation accepted. Progress updates automatically; your current library stays available.');
  }
  function selectEmbeddingAccount(id: string) {
    setEmbeddingAccount(id);
    const base = accounts.data?.find(a => a.id === id)?.config?.base_url || '';
    let host = '';
    try { host = new URL(base).hostname; } catch { /* Custom endpoint: keep model selection explicit. */ }
    setEmbedding(host === 'api.stali.vn' ? 'req/text-embedding-3-small' : host === 'api.openai.com' ? 'text-embedding-3-small' : '');
  }
  const accountName = (id?: string) => accounts.data?.find(a => a.id === id)?.name || '—';
  return <div className="space-y-5">
    <div className="rounded-xl border border-border p-4 space-y-3">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div><h3 className="font-semibold">Story library</h3>
          <p role="status" className="text-sm text-content-secondary">{running ? 'Preparing your library…' : active ? 'Ready to write stories' : 'Prepare once before writing your first story'}</p>
        </div>
        <Button disabled={pending || running || !valid || !status.data} onClick={() => perform(() => prepare())}>
          {pending ? 'Saving…' : running ? 'Preparing…' : resumable ? 'Continue preparation' : 'Prepare story library'}
        </Button>
      </div>
      <p className="text-sm text-content-secondary">The app chooses the next step automatically. Changing the embedding model only updates vectors and keeps existing story analysis.</p>
      {active && <p className="text-sm">{active.coverage?.techniques || 0} techniques · {active.coverage?.sources || 0} indexed stories / {status.data?.library_sources || 0} stored stories</p>}
      {!!active && (status.data?.library_sources || 0) > (active.coverage?.sources || 0) && <p className="text-xs text-content-secondary">Extra stored stories are included only when rebuilding the library in Advanced.</p>}
      {!valid && <p className="text-sm text-content-secondary">Choose your AI accounts and embedding model in Advanced to get started.</p>}
      {running && <div className="space-y-1">
        <progress className="w-full" max={100} value={percent} aria-label="Library preparation progress" />
        <p className="text-sm text-content-secondary">{progress?.total_vectors ? `${progress.completed_vectors || 0} / ${progress.total_vectors} vectors · ${percent}%` : job?.status === 'queued' ? 'Waiting for the worker…' : 'Analyzing source stories…'}</p>
      </div>}
      {notice && <p role="status" className="text-sm text-status-success">{notice}</p>}
      {error && <p role="alert" className="text-sm text-status-danger">{error}</p>}
      {job?.status === 'failed' && <p role="alert" className="text-sm text-status-danger">{job.error} {active ? 'Your previous library is still available.' : ''}</p>}
    </div>
    <details className="rounded-xl border border-border p-4" open={!valid || undefined}>
      <summary className="cursor-pointer font-medium">Advanced · AI accounts & library maintenance</summary>
      <div className="space-y-4 pt-4">
        <div className="grid gap-4 md:grid-cols-2">
          <label>Writing & QA account<Select value={writer} onChange={e => setAccount(e.target.value)}>
            <option value="">Choose account</option>{accounts.data?.filter(a => a.type === 'ai').map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
          </Select></label>
          <label>Embedding account<Select value={embedAccount} onChange={e => selectEmbeddingAccount(e.target.value)}>
            <option value="">Choose embedding account</option>{accounts.data?.filter(a => a.type === 'ai').map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
          </Select></label>
          <label>Embedding model<Input value={embedding ?? config?.embedding_model ?? ''} onChange={e => setEmbedding(e.target.value)} list="studio-embedding-models" placeholder="Exact model ID from your provider" /></label>
        </div>
        <datalist id="studio-embedding-models">
          {['req/text-embedding-3-small', 'req/text-embedding-3-large', 'req/gemini-embedding-2', 'req/mistral-embed'].map(id => <option key={id} value={id} />)}
        </datalist>
        <p className="text-sm text-content-secondary">Text model · {accounts.data?.find(a => a.id === writer)?.config?.text_model || '—'} · <Link className="text-accent underline" to="/accounts">Edit in Accounts</Link></p>
        <p className="text-sm text-content-secondary">Active embedding: {accountName(active?.embedding_account_id)} · {active?.embedding_model || 'None'}. Selected: {accountName(embedAccount)} · {model || 'None'}.</p>
        <Button variant="outline" disabled={pending || !valid} onClick={() => perform(async () => { await save(); setNotice('Settings saved. Prepare the library to apply an embedding model change.'); })}>Save settings</Button>
        <div className="border-t border-border pt-4 space-y-3">
          <p className="text-sm">Rebuild analyzes stored stories and compiles techniques again. It uses additional AI calls. Model changes do not require this.</p>
          <label className="flex gap-2 text-sm"><input type="checkbox" checked={allowRebuild} onChange={e => setAllowRebuild(e.target.checked)} />Include all stored stories and rebuild their analysis</label>
          <Button variant="outline" disabled={pending || running || !valid || !allowRebuild} onClick={() => perform(() => prepare('rebuild'))}>Rebuild library</Button>
        </div>
        {job && <div className="text-xs text-content-secondary space-y-1">
          <p>Latest operation: {job.mode === 'reembed' ? 'Update vectors only' : 'Build library'} · {job.status} · {job.embedding_model}</p>
          {progress?.dimension && <p>Dimensions: {progress.dimension} · Vectors: {progress.completed_vectors || 0}/{progress.total_vectors || 0}</p>}
          {progress?.started_at && <p>Started: {new Date(progress.started_at).toLocaleString()} {progress.finished_at && `· Finished: ${new Date(progress.finished_at).toLocaleString()}`}</p>}
          {job.usage && <p>{job.usage.calls} API calls · {job.usage.input_tokens.toLocaleString()} input tokens · {job.usage.output_tokens.toLocaleString()} output tokens{job.usage.unknown_calls ? ` · ${job.usage.unknown_calls} calls without token usage reported` : ''}</p>}
        </div>}
      </div>
    </details>
  </div>;
}
