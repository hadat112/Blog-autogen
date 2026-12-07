import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { ArrowUp, ExternalLink, History, LoaderCircle, Plus, Send, Settings2, SlidersHorizontal, Sparkles } from 'lucide-react';
import { studio } from '../../api/storyStudio';
import { getPipelines } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Input } from '../../components/ui/Input';
import { Select } from '../../components/ui/Select';
import { Textarea } from '../../components/ui/Textarea';
import { CopyButton } from '../../components/ui/CopyButton';
import { StudioDialog } from './StudioDialog';
import { StudioSettings } from './StudioSettings';
import { legacyFirstPart } from './storyParts';

export default function StoryStudio() {
  const cache = useQueryClient();
  const [params, setParams] = useSearchParams();
  const runId = params.get('run') || '';
  const [page, setPage] = useState(1);
  const [messages, setMessages] = useState<Record<string, string>>({});
  const [pipelineId, setPipelineId] = useState('');
  const [legacyPipelines, setLegacyPipelines] = useState<Record<string, string>>({});
  const [publishingNow, setPublishingNow] = useState(false);
  const [words, setWords] = useState(3000);
  const [modal, setModal] = useState<'options' | 'settings' | 'history' | null>(null);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const busy = useRef(false);
  const operations = useRef(new Map<string, string>());
  const reader = useRef<HTMLDivElement>(null);
  const response = useRef<HTMLElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const messageKey = runId || 'new';
  const message = messages[messageKey] || '';
  const status = useQuery({ queryKey: ['studio-status'], queryFn: studio.status, refetchInterval: 3000 });
  const pipelines = useQuery({ queryKey: ['pipelines', 'available'], queryFn: () => getPipelines(true).then(result => result.data) });
  const history = useQuery({ queryKey: ['studio-runs', page], queryFn: () => studio.runs(page), refetchInterval: 3000 });
  const detail = useQuery({ queryKey: ['studio-run', runId], queryFn: () => studio.run(runId), enabled: !!runId,
    refetchInterval: query => ['queued', 'running', 'publishing'].includes(query.state.data?.status || '') ? 2000 : false });
  const run = detail.data;
  const revision = run?.revisions?.at(-1);
  const draft = revision?.content;
  const working = !!run && ['queued', 'running'].includes(run.status);
  const canRevise = !!draft && ['awaiting_review', 'publish_failed'].includes(run?.status || '');
  const pinnedPipelineId = run?.payload.pipeline_id || run?.publication?.pipeline_id;
  const activePipelineId = runId ? pinnedPipelineId || legacyPipelines[runId] || '' : pipelineId;
  const availablePipelines = (pipelines.data || []).filter(pipeline => pipeline.is_active && pipeline.language?.trim() && pipeline.step_accounts?.wp
    && (!runId || pinnedPipelineId || pipeline.language.trim().toLowerCase() === run?.payload.language.trim().toLowerCase()));
  const selectedPipeline = availablePipelines.find(pipeline => pipeline.id === activePipelineId);
  const pipelineName = run?.payload.pipeline_snapshot?.name || run?.publication?.pipeline_name || selectedPipeline?.name;
  const canPublish = !!draft && ['awaiting_review', 'approved', 'publish_failed'].includes(run?.status || '');
  const isPublished = run?.status === 'published';
  const postCreated = isPublished || run?.status === 'wordpress_created';
  const publishing = publishingNow || run?.status === 'publishing';
  const hasParts = !!draft?.part_1?.trim() && draft.story.startsWith(draft.part_1);
  const part1 = hasParts ? draft!.part_1! : draft ? legacyFirstPart(draft.story) : '';
  const part1Words = part1.match(/\S+/gu)?.length || 0;
  const validOptions = !!selectedPipeline && Number.isInteger(words) && words >= 1 && words <= 10000;
  const canSend = !pending && !!message.trim() && (runId ? canRevise : !!status.data?.active_index_version && validOptions);
  const revisionMessages = run?.audit?.flatMap(event => {
    const data = event.data as { decision?: string; note?: string; draft_version?: number } | null;
    return event.event === 'reviewed' && data?.decision === 'revise' && data.note
      ? [{ note: data.note, version: data.draft_version }] : [];
  }) || [];

  useEffect(() => {
    setError('');
  }, [runId]);
  useEffect(() => {
    if (reader.current) reader.current.scrollTop = response.current ? Math.max(0, response.current.offsetTop - 24) : 0;
  }, [runId, revision?.version]);

  async function perform(signature: string, action: (requestId: string) => Promise<unknown>) {
    if (busy.current) return;
    busy.current = true; setPending(true); setError('');
    const requestId = operations.current.get(signature) || crypto.randomUUID();
    operations.current.set(signature, requestId);
    try {
      await action(requestId);
      operations.current.delete(signature);
      await Promise.all(['studio-run', 'studio-runs', 'studio-status'].map(key => cache.invalidateQueries({ queryKey: [key] })));
    } catch (e) {
      const failure = e as { response?: { data?: { message?: string; detail?: string } } };
      const text = failure.response?.data?.message || failure.response?.data?.detail;
      setError(typeof text === 'string' ? text : 'Could not send. Your message is saved here; please retry.');
      await cache.invalidateQueries({ queryKey: ['studio-run', runId] });
    } finally { busy.current = false; setPending(false); }
  }
  function selectRun(id: string) {
    setParams(id ? { run: id } : {}); setModal(null);
  }
  async function send() {
    if (!canSend) return;
    const text = message.trim();
    const key = messageKey;
    const signature = JSON.stringify(runId ? { runId, version: run?.draft_version, text }
      : { text, pipelineId, words });
    await perform(signature, async requestId => {
      if (runId && run) {
        await studio.review(run.id, { decision: 'revise', note: text, draft_version: run.draft_version, request_id: requestId });
      } else {
        const created = await studio.start({ brief: text, pipeline_id: pipelineId, target_words: words, request_id: requestId });
        setParams({ run: created.id });
      }
      setMessages(previous => ({ ...previous, [key]: '' }));
    });
  }
  async function publishStory() {
    if (!run || !canPublish || busy.current) return;
    if (!activePipelineId) { setModal('options'); return; }
    setPublishingNow(true);
    try {
      await perform(`publish:${run.id}:${run.draft_version}:${activePipelineId}`, async requestId => {
        const result = await studio.publish(run.id, { draft_version: run.draft_version, pipeline_id: activePipelineId, request_id: requestId });
        cache.setQueryData(['studio-run', run.id], (previous: typeof run) => previous ? { ...previous, ...result.data } : result.data);
      });
    } finally { setPublishingNow(false); }
  }
  const pipelineControl = <label className="block min-w-0 text-sm">
    <span className="sr-only">Pipeline</span>
    <Select aria-label="Pipeline" className="h-8 min-w-0 truncate py-1 text-xs" value={activePipelineId}
      disabled={!!pinnedPipelineId || pending || pipelines.isPending || (!!runId && !run)}
      onChange={event => {
        const value = event.currentTarget.value;
        if (runId) setLegacyPipelines(previous => ({ ...previous, [runId]: value }));
        else setPipelineId(value);
      }}>
      <option value="">{pipelines.isPending ? 'Loading pipelines…' : 'Choose pipeline'}</option>
      {pinnedPipelineId && !selectedPipeline && <option value={pinnedPipelineId}>{pipelineName || 'Saved pipeline'} · {run?.payload.language}</option>}
      {availablePipelines.map(pipeline => <option key={pipeline.id} value={pipeline.id}>{pipeline.name} · {pipeline.language}</option>)}
    </Select>
  </label>;
  const recentStories = <div className="flex min-h-0 flex-1 flex-col gap-3">
    <div className="min-h-0 flex-1 space-y-1 overflow-y-auto overscroll-contain">
      {history.data?.map(item => <button key={item.id} aria-current={item.id === runId ? 'page' : undefined}
        className={'block w-full rounded-xl p-3 text-left transition-colors ' + (item.id === runId ? 'bg-accent/10 text-content-primary' : 'text-content-secondary hover:bg-surface-subtle')}
        disabled={pending} onClick={() => selectRun(item.id)}>
        <span className="line-clamp-2 text-sm leading-5 break-words">{item.payload.brief}</span>
        <small className="mt-1 block text-[11px] text-content-tertiary">{item.status === 'awaiting_review' ? 'Ready to review' : item.status}</small>
      </button>)}
      {!history.data?.length && <p className="p-3 text-sm text-content-secondary">Your stories will appear here.</p>}
    </div>
    <div className="flex shrink-0 justify-between gap-2 border-t border-border-subtle pt-3">
      <Button size="sm" variant="ghost" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
      <Button size="sm" variant="ghost" disabled={(history.data?.length || 0) < 20} onClick={() => setPage(page + 1)}>Next</Button>
    </div>
  </div>;

  return <div className="flex h-full min-h-0 flex-col overflow-hidden text-content-primary">
    <header className="flex shrink-0 items-center justify-between gap-2 border-b border-border-default pb-3">
      <div className="flex min-w-0 items-center gap-2">
        <Button size="sm" variant="outline" disabled={pending} onClick={() => { selectRun(''); input.current?.focus(); }}><Plus size={15} className="mr-1.5" />New story</Button>
        <Button size="icon" variant="ghost" className="md:hidden" aria-label="History" onClick={() => setModal('history')}><History size={18} /></Button>
        <span className="hidden truncate text-xs text-content-secondary lg:block">{run ? `${pipelineName || run.payload.language} · ${run.payload.target_words.toLocaleString()} words` : 'Your writing desk'}</span>
      </div>
      <div className="flex shrink-0 items-center gap-1">
        <Button size="icon" variant="ghost" aria-label="Writing options" title="Writing options" onClick={() => setModal('options')}><SlidersHorizontal size={18} /></Button>
        <Button size="icon" variant="ghost" aria-label="AI settings" title="AI settings" onClick={() => setModal('settings')}><Settings2 size={18} /></Button>
      </div>
    </header>
    <div className="flex min-h-0 flex-1 gap-4 pt-3">
      <aside aria-label="Recent stories" className="hidden w-52 shrink-0 flex-col border-r border-border-default pr-3 md:flex">
        <h2 className="mb-3 px-3 text-xs font-medium text-content-secondary">RECENT STORIES</h2>{recentStories}
      </aside>
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <div ref={reader} role="region" aria-label="Story conversation" tabIndex={0}
          className="relative min-h-0 flex-1 overflow-y-auto overscroll-contain rounded-lg focus-visible:outline focus-visible:outline-accent [scrollbar-gutter:stable]">
          <div className="mx-auto max-w-3xl space-y-6 px-2 py-4 sm:px-6">
            {!runId && <div className="flex min-h-48 flex-col items-center justify-center space-y-3 py-8 text-center sm:py-16">
              <div className="rounded-2xl bg-accent/10 p-3 text-accent"><Sparkles size={24} /></div>
              <h1 className="text-2xl font-semibold tracking-tight">What story shall we tell?</h1>
              <p className="max-w-sm text-sm leading-6 text-content-secondary">Start with a character, an unexpected moment, or a question. Shape the story together, one message at a time.</p>
            </div>}
            {runId && detail.isPending && <p role="status" className="text-sm text-content-secondary">Loading story…</p>}
            {detail.isError && runId && <div role="alert" className="space-y-2"><p>Could not load this story.</p><Button variant="outline" onClick={() => detail.refetch()}>Reload story</Button></div>}
            {run && <>
              <div className="ml-auto max-w-[90%] rounded-2xl rounded-tr-sm bg-surface-subtle px-4 py-3">
                <p className="mb-1 text-[11px] font-medium text-content-secondary">YOUR IDEA</p><p className="whitespace-pre-wrap text-sm leading-6 break-words">{run.payload.brief}</p>
              </div>
              {revisionMessages.map((item, index) => <div key={index} className="ml-auto max-w-[90%] rounded-2xl rounded-tr-sm bg-surface-subtle px-4 py-3">
                <p className="mb-1 text-[11px] text-content-secondary">YOUR REVISION · VERSION {item.version}</p><p className="whitespace-pre-wrap text-sm leading-6 break-words">{item.note}</p>
              </div>)}
              <div className="flex items-center gap-2 text-xs text-content-secondary">
                {working ? <LoaderCircle size={14} className="animate-spin" /> : <Sparkles size={14} className="text-accent" />}
                {working ? 'Writing story…' : publishing ? 'Publishing to WordPress…' : isPublished ? 'Published · Final story' : postCreated ? 'Post created in WordPress' : canRevise ? `Ready to publish · Version ${revision?.version}` : run.status}
              </div>
              {run.error && <div role="alert" className="space-y-2 rounded-xl border border-border-default p-4 text-sm"><p>{run.status.startsWith('publish_') ? run.error : 'Could not finish this story. Your saved work is safe.'}</p>
                {run.status === 'failed' && <Button variant="outline" disabled={pending} onClick={() => perform(`retry:${run.id}`, requestId => studio.retry(run.id, requestId))}>Retry saved run</Button>}</div>}
              {draft && <article ref={response} className="space-y-6 break-words pb-3">
                <header className="space-y-3">
                  <div className="flex items-center justify-between gap-3"><span className="text-xs font-medium text-content-secondary">TITLE</span><CopyButton label="Copy title" value={draft.title} /></div>
                  <h1 className="text-2xl font-semibold leading-snug tracking-tight sm:text-3xl">{draft.title}</h1>
                </header>
                <section aria-label="Part 1" className="space-y-3 rounded-xl border border-accent/15 bg-accent/5 p-4">
                  <div className="flex items-center justify-between gap-3"><div><h2 className="text-sm font-medium">Part 1</h2><p className="mt-1 text-xs text-content-secondary">Facebook caption · {part1Words.toLocaleString()} words</p></div><CopyButton label="Copy Part 1" value={part1} /></div>
                  {!hasParts && <p className="text-xs text-content-secondary">Opening excerpt from an earlier story. New versions include a planned cliffhanger.</p>}
                  <div role="region" aria-label="Part 1 text" tabIndex={0} className="max-h-80 overflow-y-auto overscroll-contain whitespace-pre-wrap pr-2 leading-7 focus-visible:outline focus-visible:outline-accent">{part1}</div>
                </section>
                <section aria-label="Content" className="space-y-3">
                  <div className="flex items-center justify-between gap-3"><h2 className="text-xs font-medium text-content-secondary">CONTENT · FULL STORY</h2><CopyButton label="Copy content" value={draft.story} /></div>
                  <div className="whitespace-pre-wrap text-[17px] leading-8">{draft.story}</div>
                </section>
              </article>}
              {(run.revisions?.length || 0) > 1 && <details className="border-t border-border-default pt-4 text-sm"><summary className="cursor-pointer text-content-secondary">Previous versions</summary>
                {run.revisions?.slice(0, -1).map(item => <details key={item.version} className="mt-3"><summary className="cursor-pointer">Version {item.version}</summary><p className="mt-3 whitespace-pre-wrap leading-7">{item.content.story}</p></details>)}
              </details>}
              <details className="border-t border-border-default pt-4 text-xs text-content-secondary"><summary className="cursor-pointer">Usage & audit</summary>
                {status.data?.trace_ui_url && <a className="mt-2 inline-block text-accent underline" href={status.data.trace_ui_url} target="_blank" rel="noreferrer">Open trace viewer</a>}
                {run.usage && <p className="mt-2">{run.usage.calls} calls · {run.usage.input_tokens} input tokens · {run.usage.output_tokens} output tokens{run.usage.unknown_calls ? ` · Usage incomplete for ${run.usage.unknown_calls} calls` : ''}</p>}
                {!!run.usage?.cache_reported_calls && <p>{run.usage.cached_input_tokens} cached input tokens · {run.usage.uncached_input_tokens} uncached input tokens · {run.usage.cache_reported_calls} calls reporting cache{run.usage.cache_hit_rate != null ? ` · ${Math.round(run.usage.cache_hit_rate * 100)}% cache hit` : ''}</p>}
                <pre className="mt-3 whitespace-pre-wrap break-all">{JSON.stringify({ attempts: run.attempts, audit: run.audit }, null, 2)}</pre>
              </details>
            </>}
          </div>
        </div>
        <footer className="z-10 shrink-0 pt-3" style={{ paddingBottom: 'max(0.25rem, env(safe-area-inset-bottom))' }}>
          <div className="mx-auto max-w-3xl sm:px-6">
            {error && <p role="alert" className="mb-2 rounded-lg bg-status-danger/10 p-3 text-sm text-status-danger">{error}</p>}
            {!runId && !status.data?.active_index_version && <p className="mb-2 text-sm text-content-secondary">Your knowledge library is not ready. <button className="text-accent underline" onClick={() => setModal('settings')}>Set up library</button> to start writing.</p>}
            <form aria-label="Story composer" onSubmit={event => { event.preventDefault(); void send(); }} className="rounded-2xl border border-border-strong bg-surface p-3 shadow-sm focus-within:border-accent/60">
              <label htmlFor="studio-message" className="sr-only">Message</label>
              <Textarea id="studio-message" ref={input} rows={2} value={message} aria-describedby="composer-help"
                disabled={pending || (!!runId && !canRevise)}
                onChange={event => {
                  const value = event.currentTarget.value;
                  setMessages(previous => ({ ...previous, [messageKey]: value }));
                }}
                onKeyDown={event => {
                  if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
                    event.preventDefault(); void send();
                  }
                }}
                className="min-h-12 max-h-32 resize-none border-0 bg-transparent p-0 text-[15px] leading-6 shadow-none focus-visible:ring-0"
                placeholder={working ? 'Writing your story…' : publishing ? 'Publishing your story…' : postCreated ? 'Post created in WordPress. Start a new story to keep writing.' : run?.status === 'approved' ? 'Ready to publish this approved story.' : run?.status === 'publish_unknown' ? 'Check WordPress to verify the publication result.' : run?.status === 'failed' ? 'Retry the saved run to continue.' : runId ? 'What would you like to change?' : 'Tell me your story idea…'} />
              <div className="mt-2 flex items-center justify-between gap-2">
                <div className="min-w-0 max-w-56 flex-1">{pipelineControl}</div>
                <div className="flex shrink-0 items-center gap-2">
                  {draft && <Button type="button" size="sm" variant="outline" disabled={pending || !canPublish}
                    onClick={() => void publishStory()}>
                    {publishing ? <LoaderCircle size={14} className="mr-1 animate-spin" /> : <Send size={14} className="mr-1" />}{publishing ? 'Publishing…' : isPublished ? 'Published' : postCreated ? 'Post created' : 'Publish'}
                  </Button>}
                  <Button type="submit" size="icon" aria-label={runId ? 'Send revision' : 'Write story'} title={runId ? 'Send revision' : 'Write story'} disabled={!canSend} className="rounded-xl">
                    {pending ? <LoaderCircle size={17} className="animate-spin" /> : <ArrowUp size={18} />}
                  </Button>
                </div>
              </div>
            </form>
            <p id="composer-help" role="status" className="mt-1.5 text-center text-[11px] text-content-tertiary">{working ? 'Writing story… You can keep reading while you wait.' : publishing ? 'Publishing to WordPress…' : postCreated ? `WordPress status: ${run?.publication?.wp_status || 'created'}.` : run?.status === 'publish_unknown' ? 'Publication result uncertain · Check WordPress before sending again.' : `${run?.payload.target_words || words} words · Enter to send · Shift + Enter for a new line`}
              {run?.publication?.wp_url && <a className="ml-2 inline-flex items-center gap-1 text-accent underline" href={run.publication.wp_url} target="_blank" rel="noreferrer">Open post<ExternalLink size={11} /></a>}
            </p>
          </div>
        </footer>
      </div>
    </div>
    {modal === 'options' && <StudioDialog title="Writing options" onClose={() => setModal(null)}>
      <p className="text-sm leading-6 text-content-secondary">{run ? `This story is written in ${run.payload.language}. Its publishing pipeline must use the same language. Word target changes apply to your next story.` : 'The pipeline supplies the story language and WordPress destination. AI writing uses your Studio AI settings.'}</p>
      {pipelineControl}
      {pipelines.isError && <p role="alert" className="text-sm text-status-danger">Could not load pipelines. <button className="underline" onClick={() => pipelines.refetch()}>Reload pipelines</button></p>}
      {!pipelines.isPending && !availablePipelines.length && !pinnedPipelineId && <p className="text-sm text-content-secondary">No matching publishing pipeline. Add an active pipeline with a language and WordPress account in Pipelines.</p>}
      <label className="block space-y-1 text-sm">Target words<Input type="number" min={1} max={10000} value={words} onChange={event => setWords(Number(event.target.value))} /></label>
      {(!Number.isInteger(words) || words < 1 || words > 10000) && <p className="text-sm text-status-danger">Enter a whole-number word target between 1 and 10,000.</p>}
      <div className="flex justify-end"><Button onClick={() => setModal(null)}>Done</Button></div>
    </StudioDialog>}
    {modal === 'settings' && <StudioDialog title="AI settings" onClose={() => setModal(null)}><StudioSettings /></StudioDialog>}
    {modal === 'history' && <StudioDialog title="Recent stories" onClose={() => setModal(null)}><div className="flex h-[55dvh] flex-col">{recentStories}</div></StudioDialog>}
  </div>;
}
