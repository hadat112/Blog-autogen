import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { studio } from '../../api/storyStudio';
import { getAccounts } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Input } from '../../components/ui/Input';
import { Textarea } from '../../components/ui/Textarea';
import { Select } from '../../components/ui/Select';
import { CopyButton } from '../../components/ui/CopyButton';

export default function StoryStudio() {
  const cache = useQueryClient();
  const [params, setParams] = useSearchParams();
  const runId = params.get('run') || '';
  const [page, setPage] = useState(1);
  const [account, setAccount] = useState('');
  const [embeddingAccount, setEmbeddingAccount] = useState('');
  const [embedding, setEmbedding] = useState('');
  const [brief, setBrief] = useState('');
  const [language, setLanguage] = useState('English');
  const [words, setWords] = useState(1500);
  const [note, setNote] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [requestId, setRequestId] = useState(crypto.randomUUID());
  const status = useQuery({ queryKey: ['studio-status'], queryFn: studio.status, refetchInterval: 3000 });
  const accounts = useQuery({ queryKey: ['accounts'], queryFn: () => getAccounts().then(r => r.data) });
  const history = useQuery({ queryKey: ['studio-runs', page], queryFn: () => studio.runs(page), refetchInterval: 3000 });
  const detail = useQuery({ queryKey: ['studio-run', runId], queryFn: () => studio.run(runId), enabled: !!runId, refetchInterval: query => ['queued', 'running'].includes(query.state.data?.status || '') ? 2000 : false });
  const run = detail.data;
  const revision = run?.revisions?.at(-1);
  const draft = revision?.content;
  const hook = draft?.caption?.trim() && draft.story.startsWith(draft.caption)
    ? draft.caption
    : draft?.story.split(/\n\s*\n/)[0] || '';
  async function perform(action: () => Promise<unknown>) {
    setPending(true); setError('');
    try { await action(); await cache.invalidateQueries({ queryKey: ['studio-run'] }); await cache.invalidateQueries({ queryKey: ['studio-status'] }); }
    catch (e) {
      const response = e as { response?: { data?: { message?: string; detail?: string } } };
      const message = response.response?.data?.message || response.response?.data?.detail;
      setError(typeof message === 'string' ? message : 'Check the entered fields and retry.');
      await cache.invalidateQueries({ queryKey: ['studio-run'] });
    } finally { setPending(false); }
  }
  const panel = 'min-w-0 rounded-xl border border-[var(--card-border)] bg-[var(--card-bg)] text-content-primary shadow-sm p-5 space-y-4';
  return <div className="space-y-6">
    <header><h1 className="text-2xl font-bold">Story Studio</h1><p className="text-content-secondary mt-2">Create an original story, review the opening and approve the draft.</p></header>
    {notice && <p role="status">{notice}</p>}
    {error && <div role="alert" className="rounded-lg bg-red-50 text-red-800 p-4">{error}</div>}
    <details className={panel} open={!status.data?.active_index_version}>
      <summary className="cursor-pointer font-semibold">Knowledge library & AI settings</summary>
      <div className="grid gap-4 md:grid-cols-2">
        <label>Writing & QA account<Select value={account || status.data?.settings.account_id || ''} onChange={e => setAccount(e.target.value)}>
          <option value="">Choose account</option>{accounts.data?.filter(a => a.type === 'ai').map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select></label>
        <label>Embedding account<Select value={embeddingAccount || status.data?.settings.embedding_account_id || status.data?.settings.account_id || ''} onChange={e => setEmbeddingAccount(e.target.value)}>
          <option value="">Choose embedding account</option>{accounts.data?.filter(a => a.type === 'ai').map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select></label>
        <label>Multilingual embedding model<Input value={embedding || status.data?.settings.embedding_model || ''} onChange={e => setEmbedding(e.target.value)} placeholder="Embedding model supported by your provider" /></label>
      </div>
      <p className="text-sm text-content-secondary">Text model · {accounts.data?.find(a => a.id === (account || status.data?.settings.account_id))?.config?.text_model || 'Choose a writing account'} · <Link className="text-accent underline" to="/accounts">Edit model in Accounts</Link></p>
      <div className="flex gap-3 flex-wrap">
        <Button disabled={pending} onClick={() => perform(() => studio.configure(account || status.data?.settings.account_id || '', embedding || status.data?.settings.embedding_model || '', embeddingAccount || status.data?.settings.embedding_account_id || status.data?.settings.account_id))}>Save settings</Button>
        <Button variant="outline" disabled={pending} onClick={() => perform(async () => {
          await studio.testSettings(account || status.data?.settings.account_id || '', embedding || status.data?.settings.embedding_model || '', embeddingAccount || status.data?.settings.embedding_account_id || status.data?.settings.account_id);
          setNotice('Embedding connection verified.');
        })}>Test embedding</Button>
        <Button disabled={pending || ['queued', 'running'].includes(status.data?.latest_build?.status || '')} onClick={() => perform(() => status.data?.latest_build?.status === 'failed' ? studio.retryBuild(status.data.latest_build.id) : studio.build(crypto.randomUUID()))}>{status.data?.latest_build?.status === 'failed' ? 'Retry index build' : 'Build narrative index'}</Button>
      </div>
      <p role="status">Index {status.data?.active_index_version ? 'ready' : 'required'} · Latest build {status.data?.latest_build?.status || 'none'}</p>
      {status.data?.latest_build?.coverage?.sources && <p>{status.data.latest_build.coverage.techniques} techniques · {status.data.latest_build.coverage.sources} source stories</p>}
      {status.data?.latest_build?.error && <p className="text-red-600">{status.data.latest_build.error}</p>}
    </details>
    <section className={panel}>
      <label className="block font-medium">Story idea<Textarea rows={3} value={brief} onChange={e => { setBrief(e.target.value); setRequestId(crypto.randomUUID()); }} placeholder="A retired teacher receives a letter from a former pupil…" /></label>
      <div className="grid gap-4 md:grid-cols-3">
        <label>Language<Input value={language} onChange={e => { setLanguage(e.target.value); setRequestId(crypto.randomUUID()); }} /></label>
        <label>Target words<Input type="number" min={1} max={10000} value={words} onChange={e => { setWords(Number(e.target.value)); setRequestId(crypto.randomUUID()); }} /></label>
        <div className="self-end"><Button disabled={pending || !brief.trim() || !status.data?.active_index_version} onClick={() => perform(async () => {
          const created = await studio.start({ brief, language, target_words: words, request_id: requestId });
          setParams({ run: created.id }); setRequestId(crypto.randomUUID());
        })}>Write story</Button></div>
      </div>
    </section>
    <div className="grid gap-5 xl:grid-cols-[220px_minmax(0,1fr)_320px]">
      <aside className={panel}><h2 className="font-semibold">Recent stories</h2>{history.data?.map(item => <button key={item.id} className={'block w-full text-left rounded p-2 ' + (item.id === runId ? 'bg-accent/10' : 'hover:bg-surface-hover')} onClick={() => setParams({ run: item.id })}>
        <span className="line-clamp-2">{item.payload.brief}</span><small className="text-content-secondary">{item.status}</small>
      </button>)}
      <div className="flex gap-2"><Button variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button><Button variant="outline" disabled={(history.data?.length || 0) < 20} onClick={() => setPage(page + 1)}>Next</Button></div></aside>
      <section className={panel}>
        {!run && <p className="text-content-secondary">Start a story or select one from history.</p>}
        {run && <><p role="status" className="font-medium">{run.status} · {run.step}</p>
          {run.error && <div role="alert"><p>{run.error}</p><Button disabled={pending} onClick={() => perform(() => studio.retry(run.id))}>Retry saved run</Button></div>}
          {draft && <>
            <section aria-label="Hook" className="rounded-lg border border-[var(--card-border)] bg-[var(--color-bg-surface-subtle)] p-4 space-y-3">
              <div className="flex items-center justify-between gap-3"><h2 className="font-semibold">Hook</h2><CopyButton label="Copy hook" value={hook} /></div>
              <p className="whitespace-pre-wrap leading-7">{hook}</p>
            </section>
            <article className="space-y-6">
              <header className="space-y-3">
                <div className="flex items-center justify-between gap-3"><span className="font-medium">Title</span><CopyButton label="Copy title" value={draft.title} /></div>
                <h2 className="text-2xl font-semibold">{draft.title}</h2>
              </header>
              <section aria-label="Content" className="space-y-3">
                <div className="flex items-center justify-between gap-3"><h3 className="font-medium">Content</h3><CopyButton label="Copy content" value={draft.story} /></div>
                <div className="whitespace-pre-wrap text-lg leading-8">{draft.story}</div>
              </section>
            </article>
          </>}
          {draft && run.status === 'awaiting_review' && <div className="space-y-3 border-t pt-5">
            <label>Revision note<Textarea value={note} onChange={e => setNote(e.target.value)} placeholder="Describe the change you want" /></label>
            <div className="flex gap-3"><Button disabled={pending} onClick={() => perform(() => studio.review(run.id, { decision: 'approve', note: '', draft_version: run.draft_version, request_id: crypto.randomUUID() }))}>Approve draft</Button>
              <Button disabled={pending || !note.trim()} onClick={() => perform(() => studio.review(run.id, { decision: 'revise', note, draft_version: run.draft_version, request_id: crypto.randomUUID() }))}>Request revision</Button></div>
          </div>}
          {(run.revisions?.length || 0) > 1 && <details><summary>Previous versions</summary>{run.revisions?.slice(0, -1).map(r => <details key={r.version}><summary>Version {r.version}</summary><p className="whitespace-pre-wrap">{r.content.story}</p></details>)}</details>}
        </>}
      </section>
      <aside className={panel}><h2 className="font-semibold">Quality review</h2>
        {draft?.hook_qa && <div><p className="font-medium">Reader's question</p><p>{draft.hook_qa.question}</p><p>{draft.hook_qa.issue}</p></div>}
        {draft?.qa?.issues?.map((issue, i) => <div key={i} className="border-t pt-3"><p className="font-semibold">{issue.code}</p><blockquote className="italic my-2">{issue.quote}</blockquote><p>{issue.reason}</p><p className="mt-2 text-content-secondary">{issue.fix}</p></div>)}
        {draft?.qa?.status === 'pass' && <p>No issues reported by QA.</p>}
        {draft?.source_matches?.map(source => <details key={source.id}><summary>{source.title}</summary><p>{source.summary}</p></details>)}
        {!!run?.qa_history?.length && <details><summary>QA history</summary>{run.qa_history.map(item => <div key={item.revision + ':' + item.iteration} className="mt-3 text-sm">
          <p className="font-medium">Version {item.revision} · Check {item.iteration + 1} · {item.qa?.status}</p>
          {item.qa?.issues?.map((issue, index) => <p key={index} className="mt-2">{issue.code} — {issue.reason}</p>)}
        </div>)}</details>}
        {run && <details><summary>Usage & audit</summary>
          {status.data?.trace_ui_url && <a className="text-accent underline" href={status.data.trace_ui_url} target="_blank" rel="noreferrer">Open trace viewer</a>}
          {run.usage && <p className="text-sm mt-2">{run.usage.calls} calls · {run.usage.input_tokens} input tokens · {run.usage.output_tokens} output tokens{run.usage.unknown_calls ? ' · Usage incomplete for ' + run.usage.unknown_calls + ' calls' : ''}</p>}
          {!!run.usage?.cache_reported_calls && <p className="text-sm">{run.usage.cached_input_tokens} cached input tokens · {run.usage.uncached_input_tokens} uncached input tokens · {run.usage.cache_reported_calls} calls reporting cache{run.usage.cache_hit_rate != null ? ' · ' + Math.round(run.usage.cache_hit_rate * 100) + '% cache hit' : ''}</p>}
          <pre className="whitespace-pre-wrap text-xs mt-3 break-all">{JSON.stringify({ attempts: run.attempts, audit: run.audit }, null, 2)}</pre></details>}
      </aside>
    </div>
  </div>;
}
