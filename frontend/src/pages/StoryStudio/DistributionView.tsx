import { useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, ExternalLink, Languages, LoaderCircle, Send } from 'lucide-react';
import { getAccounts, getPipelines } from '../../api/client';
import { studio, type StudioTranslation } from '../../api/storyStudio';
import { Button } from '../../components/ui/Button';
import { Select } from '../../components/ui/Select';
import { Input } from '../../components/ui/Input';
import { CopyButton } from '../../components/ui/CopyButton';
import { StudioDialog } from './StudioDialog';
import { JobProgress } from './JobProgress';

function languageKey(language: string) {
  const key = language.trim().toLowerCase();
  return ({ bulgaria: 'bulgarian', hungary: 'hungarian', 'english (us)': 'english', en: 'english', ro: 'romanian' } as Record<string, string>)[key] || key;
}
const label = (value: string) => ({ waiting_translation: 'Waiting for translation', ready: 'Ready',
  translating: 'Translating…', queued: 'Queued', cancelling: 'Cancelling…', cancelled: 'Cancelled', needs_review: 'Needs review', publishing: 'Publishing…',
  update_required: 'Earlier version exists · update explicitly', superseded: 'Replaced by a newer version', published: 'Published', wordpress_created: 'Post created', unknown: 'Check WordPress', failed: 'Failed' } as Record<string, string>)[value] || value;

export function DistributionView({ runId, version, defaultAccountId, onBack }: {
  runId: string; version: number; defaultAccountId?: string; onBack: () => void;
}) {
  const cache = useQueryClient();
  const [selected, setSelected] = useState<string[]>([]);
  const [accountId, setAccountId] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [previewId, setPreviewId] = useState('');
  const [previewPart, setPreviewPart] = useState<'part_1' | 'part_2' | 'story'>('part_1');
  const [postIds, setPostIds] = useState<Record<string, string>>({});
  const busy = useRef(false);
  const requests = useRef(new Map<string, string>());
  const pipelines = useQuery({ queryKey: ['pipelines', 'available'], queryFn: () => getPipelines(true).then(r => r.data) });
  const accounts = useQuery({ queryKey: ['accounts'], queryFn: () => getAccounts().then(r => r.data) });
  const distribution = useQuery({ queryKey: ['studio-distribution', runId, version],
    queryFn: () => studio.distribution(runId, version), refetchInterval: 2500 });
  const data = distribution.data;
  const available = (pipelines.data || []).filter(p => p.is_active && p.language?.trim() && p.step_accounts?.wp);
  const aiAccounts = (accounts.data || []).filter(a => a.type === 'ai' && a.config.text_model);
  const activeAccount = accountId || defaultAccountId || aiAccounts[0]?.id || '';
  const chosen = available.filter(p => selected.includes(p.id));
  const languages = new Set(chosen.map(p => languageKey(p.language)));
  const preview = data?.translations.find(item => item.id === previewId);
  const stale = !!data && data.latest_version !== version;
  const running = data?.translations.some(t => ['queued', 'translating', 'cancelling'].includes(t.status))
    || data?.deliveries.some(d => ['publishing', 'cancelling'].includes(d.status) || (d.auto_publish && ['ready', 'waiting_translation'].includes(d.status)));

  const canCancel = data?.translations.some(t => ['queued', 'translating'].includes(t.status))
    || data?.deliveries.some(d => ['waiting_translation', 'ready', 'update_required', 'publishing'].includes(d.status));

  async function perform(key: string, action: (requestId: string) => Promise<unknown>) {
    if (busy.current) return;
    busy.current = true; setPending(true); setError('');
    const requestId = requests.current.get(key) || crypto.randomUUID();
    requests.current.set(key, requestId);
    try {
      await action(requestId);
      requests.current.delete(key);
      await cache.invalidateQueries({ queryKey: ['studio-distribution', runId, version] });
    } catch (e) {
      const failure = e as { response?: { data?: { message?: string; detail?: string } } };
      const message = failure.response?.data?.detail || failure.response?.data?.message;
      setError(typeof message === 'string' ? message : 'Could not complete this action. Saved results remain available; retry this action.');
    } finally { busy.current = false; setPending(false); }
  }
  async function submit(action: 'translate' | 'translate_publish') {
    const pipelineIds = chosen.map(p => p.id).sort();
    await perform(JSON.stringify({ action, pipelineIds, activeAccount }), requestId => studio.distribute(runId, {
      draft_version: version, pipeline_ids: pipelineIds, translation_account_id: activeAccount, action, request_id: requestId,
    }));
  }
  const usage = data?.translation_usage;
  function tokenUsage(item: StudioTranslation) {
    return `${item.usage.input_tokens.toLocaleString()} input · ${item.usage.output_tokens.toLocaleString()} output${item.usage.unknown_calls ? ' · some usage unreported' : ''}`;
  }

  return <div className="flex h-full min-h-0 flex-col text-content-primary">
    <header className="flex shrink-0 items-center justify-between gap-3 border-b border-border-default pb-3">
      <Button variant="ghost" size="sm" disabled={pending} onClick={onBack}><ArrowLeft size={16} className="mr-2" />Back to source</Button>
      <span className="text-xs text-content-secondary">2 / 2 · Translate & publish</span>
    </header>
    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain [scrollbar-gutter:stable]">
      <div className="mx-auto max-w-5xl space-y-7 px-2 py-6 sm:px-5">
        <div><p className="mb-2 text-xs font-medium text-accent">FINALIZED SOURCE · VERSION {version} · {data?.source_language || 'English'}</p>
          <h1 className="text-2xl font-semibold leading-snug tracking-tight">{data?.source_title || 'Translate & publish'}</h1>
          <p className="mt-2 text-sm text-content-secondary">Choose destinations. Pipelines with the same language share one full translation.</p>
        </div>
        {stale && <p role="status" className="rounded-xl border border-border-strong p-4 text-sm">A newer source exists. These jobs keep version {version}. Go back to finalize and distribute the latest source.</p>}
        {distribution.isError && <p role="alert">Could not load distribution. <button className="underline" onClick={() => distribution.refetch()}>Reload</button></p>}
        <section aria-label="Publishing pipelines" className="overflow-hidden rounded-2xl border border-border-default">
          <div className="flex items-center justify-between gap-3 border-b border-border-default bg-surface-subtle px-4 py-3">
            <h2 className="text-sm font-semibold">Publishing pipelines</h2>
            <Button variant="ghost" size="sm" disabled={pending || stale || !available.length} onClick={() => setSelected(selected.length === available.length ? [] : available.map(p => p.id))}>
              {selected.length === available.length && available.length ? 'Clear selection' : 'Select all'}</Button>
          </div>
          {pipelines.isPending && <p className="p-4 text-sm">Loading pipelines…</p>}
          {pipelines.isError && <p role="alert" className="p-4 text-sm">Could not load pipelines. <button className="underline" onClick={() => pipelines.refetch()}>Reload</button></p>}
          {!pipelines.isPending && !pipelines.isError && !available.length && <p className="p-4 text-sm text-content-secondary">Add an active pipeline with a language and WordPress account in Pipelines.</p>}
          {available.map(pipeline => {
            const sameLanguage = available.filter(p => languageKey(p.language) === languageKey(pipeline.language)).length;
            return <label key={pipeline.id} className="flex cursor-pointer items-center gap-3 border-b border-border-subtle px-4 py-3 last:border-0 hover:bg-surface-subtle">
              <input type="checkbox" className="h-4 w-4 shrink-0 accent-current" checked={selected.includes(pipeline.id)} disabled={pending || stale}
                onChange={event => { const checked = event.currentTarget.checked; setSelected(old => checked ? [...old, pipeline.id] : old.filter(id => id !== pipeline.id)); }} />
              <span className="min-w-0 flex-1 truncate text-sm font-medium">{pipeline.name}</span>
              <span className="text-xs capitalize text-content-secondary">{languageKey(pipeline.language)}{sameLanguage > 1 ? ' · shared translation' : ''}</span>
            </label>;
          })}
        </section>
        <div className="flex flex-wrap items-end justify-between gap-4">
          <label className="block w-full space-y-1 text-sm sm:w-80">Translation AI account
            <Select value={activeAccount} disabled={pending || accounts.isPending} onChange={event => setAccountId(event.currentTarget.value)}>
              <option value="">Choose AI account</option>{aiAccounts.map(a => <option key={a.id} value={a.id}>{a.name} · {a.config.text_model}</option>)}
            </Select>
          </label>
          <p className="text-sm text-content-secondary">{chosen.length} destinations · {languages.size} distinct languages</p>
        </div>
        {accounts.isError && <p role="alert" className="text-sm">Could not load AI accounts. <button className="underline" onClick={() => accounts.refetch()}>Reload</button></p>}
        {!!data?.translations.length && <section className="space-y-3" aria-label="Translations">
          <h2 className="text-sm font-semibold">Translations</h2>
          <div className="grid gap-3 sm:grid-cols-2">{data.translations.map(item => <div key={item.id} className="space-y-3 rounded-xl border border-border-default p-4">
            <div className="flex items-center justify-between gap-3"><h3 className="text-sm font-medium capitalize">{item.language}</h3><span role="status" className="text-xs text-content-secondary">{label(item.status)}</span></div>
            <p className="text-xs text-content-tertiary">{item.model} · {tokenUsage(item)}</p>
            {item.error && <p className="text-xs text-status-danger">{item.error}</p>}
            <JobProgress progress={item.progress} status={item.status} />
            <div className="flex flex-wrap gap-2">{['queued', 'translating'].includes(item.status) && <Button size="sm" variant="outline" disabled={pending} onClick={() => void perform('cancel-translation:' + item.id, requestId => studio.cancelTranslation(item.id, requestId))}>Cancel</Button>}{item.status === 'ready' && <Button size="sm" variant="outline" onClick={() => { setPreviewId(item.id); setPreviewPart('part_1'); }}>Preview & copy</Button>}
              {['failed', 'needs_review', 'cancelled'].includes(item.status) && <Button size="sm" variant="outline" disabled={pending} onClick={() => void perform('retry:' + item.id, requestId => studio.retryTranslation(item.id, requestId))}>{item.status === 'cancelled' ? 'Resume translation' : 'Retry this language'}</Button>}</div>
          </div>)}</div>
        </section>}
        {!!data?.deliveries.length && <section className="space-y-3" aria-label="Destination status"><h2 className="text-sm font-semibold">Publication by destination</h2>
          {data.deliveries.map(item => <div key={item.id} className="space-y-2 rounded-xl border border-border-default p-4">
            <div className="flex flex-wrap items-center justify-between gap-3"><div><h3 className="text-sm font-medium">{item.pipeline_name}</h3><p className="mt-1 text-xs text-content-secondary">{item.language} · {label(item.status)}{item.auto_publish && ['ready', 'waiting_translation'].includes(item.status) ? ' · auto publish requested' : ''}</p></div>
              {item.wp_url ? <div className="flex shrink-0 items-center gap-3"><a className="inline-flex items-center gap-1 text-sm text-accent underline" href={item.wp_url} target="_blank" rel="noreferrer">Open post<ExternalLink size={13} /></a><CopyButton label="Copy link" value={item.wp_url} /></div>
                : item.requires_update && ['update_required', 'ready', 'failed', 'waiting_translation', 'cancelled'].includes(item.status)
                  ? <Button size="sm" variant="outline" disabled={pending} onClick={() => void perform('update:' + item.id, requestId => studio.updateDelivery(item.id, requestId))}>Update previous version</Button>
                  : ['ready', 'failed', 'waiting_translation', 'cancelled'].includes(item.status) && <Button size="sm" variant="outline" disabled={pending || item.auto_publish && item.status !== 'failed'}
                  onClick={() => void perform('publish:' + item.id, requestId => studio.publishDelivery(item.id, requestId))}>{item.status === 'cancelled' ? 'Resume publish' : item.status === 'failed' ? 'Retry publish' : item.auto_publish ? 'Publish queued' : 'Publish'}</Button>}
            </div>
            {item.error && <p className="text-xs text-status-danger">{item.error}</p>}
            <JobProgress progress={item.progress} status={item.status} />
            {['waiting_translation', 'ready', 'update_required', 'publishing'].includes(item.status) && <Button size="sm" variant="outline" disabled={pending} onClick={() => void perform('cancel-delivery:' + item.id, requestId => studio.cancelDelivery(item.id, requestId))}>Cancel publication</Button>}
            {item.status === 'unknown' && <div className="flex max-w-md gap-2"><Input aria-label={`WordPress post ID for ${item.pipeline_name}`} type="number" min={1} placeholder="Existing WordPress post ID" value={postIds[item.id] || ''}
              onChange={event => { const value = event.currentTarget.value; setPostIds(old => ({ ...old, [item.id]: value })); }} />
              <Button size="sm" variant="outline" disabled={pending || !Number.isInteger(Number(postIds[item.id])) || Number(postIds[item.id]) < 1}
                onClick={() => void perform('receipt:' + item.id + ':' + postIds[item.id], requestId => studio.reconcile(item.id, Number(postIds[item.id]), requestId))}>Verify receipt</Button></div>}
          </div>)}
        </section>}
        {usage && <p className="pb-3 text-xs text-content-secondary">Translation usage: {usage.calls} calls · {usage.input_tokens.toLocaleString()} input · {usage.output_tokens.toLocaleString()} output · {usage.cached_input_tokens.toLocaleString()} cached input{usage.unknown_calls ? ` · ${usage.unknown_calls} calls with unreported usage` : ''}. Source writing usage is separate.</p>}
      </div>
    </div>
    <footer className="shrink-0 space-y-2 border-t border-border-default pt-3 pb-1">
      {error && <p role="alert" className="rounded-lg bg-status-danger/10 p-3 text-sm text-status-danger">{error}</p>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p role="status" className="text-xs text-content-secondary">{running ? 'Jobs continue in the background. You can leave this page.' : 'Translations include the full story, hook and both parts.'}</p>
        <div className="flex flex-wrap gap-2"><Button variant="outline" disabled={pending || !canCancel} title="Cancel running and queued jobs for this source version" onClick={() => void perform('cancel-all:' + version, requestId => studio.cancelDistribution(runId, version, requestId))}>Cancel all</Button><Button variant="outline" disabled={pending || stale || !chosen.length || !activeAccount || !data} onClick={() => void submit('translate')}><Languages size={15} className="mr-2" />Translate only</Button>
          <Button disabled={pending || stale || !chosen.length || !activeAccount || !data} onClick={() => void submit('translate_publish')}>
            {pending ? <LoaderCircle size={15} className="mr-2 animate-spin" /> : <Send size={15} className="mr-2" />}Translate & Publish</Button></div>
      </div>
    </footer>
    {preview && <StudioDialog title={`${preview.language} · translation`} onClose={() => setPreviewId('')}>
      <div className="flex items-start justify-between gap-3"><h2 className="font-semibold">{preview.content.title}</h2><CopyButton label="Copy title" value={preview.content.title || ''} /></div>
      <div className="flex flex-wrap items-center justify-between gap-2"><Select aria-label="Preview part" value={previewPart} onChange={event => setPreviewPart(event.currentTarget.value as typeof previewPart)}>
        <option value="part_1">Part 1 · Facebook caption</option><option value="part_2">Part 2</option><option value="story">Full story</option></Select>
        <CopyButton label={previewPart === 'story' ? 'Copy content' : previewPart === 'part_1' ? 'Copy Part 1' : 'Copy Part 2'} value={preview.content[previewPart] || ''} /></div>
      <p className="whitespace-pre-wrap text-base leading-8">{preview.content[previewPart]}</p>
    </StudioDialog>}
  </div>;
}
