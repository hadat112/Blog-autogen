import { useEffect, useState } from 'react';
import { Check, Circle, Clock3, LoaderCircle, X } from 'lucide-react';
import type { StudioJobProgress } from '../../api/storyStudio';

function milliseconds(value?: string | null) {
  return value ? new Date(value).getTime() : 0;
}
function duration(ms: number) {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds % 3600 / 60);
  return `${hours ? String(hours).padStart(2, '0') + ':' : ''}${String(minutes).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
}
function time(value?: string | null) {
  return value ? new Date(value).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';
}

export function JobProgress({ progress, status }: { progress?: StudioJobProgress; status: string }) {
  const [now, setNow] = useState(Date.now);
  const active = ['translating', 'publishing', 'cancelling'].includes(status);
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  const data = progress || {};
  const start = milliseconds(data.started_at);
  const end = milliseconds(data.finished_at);
  const steps = data.steps || [];
  const elapsed = data.duration_ms ?? (start ? (end || now) - start : 0);
  const done = steps.filter(step => step.status === 'done').length;
  return <div className="space-y-3 rounded-lg bg-surface-subtle p-3 text-xs">
    <div className="flex flex-wrap items-center justify-between gap-2 text-content-secondary">
      <span>{(data.source_words || 0).toLocaleString()} source words · {(data.output_words || 0).toLocaleString()} output words</span>
      <span className="inline-flex items-center gap-1 font-mono tabular-nums"><Clock3 size={12} />{start ? duration(elapsed) : ['ready', 'published', 'wordpress_created', 'failed', 'unknown'].includes(status) ? 'Timing unavailable' : 'Not started'}</span>
    </div>
    {start > 0 && <p className="text-[11px] text-content-tertiary">Started {time(data.started_at)}{end ? ` · Finished ${time(data.finished_at)}` : ''}{steps.length ? ` · ${done}/${steps.length} steps done` : ''}</p>}
    {steps.length > 0 ? <ol className="space-y-2" aria-label="Job steps">{steps.map(step => {
      const running = step.status === 'running' && active;
      const stepMs = step.duration_ms ?? (step.started_at ? (milliseconds(step.finished_at) || now) - milliseconds(step.started_at) : 0);
      return <li key={step.id} className="flex items-start gap-2">
        <span className="mt-0.5 shrink-0 text-content-tertiary">{step.status === 'done' ? <Check size={13} className="text-accent" /> : running ? <LoaderCircle size={13} className="animate-spin" /> : ['failed', 'cancelled'].includes(step.status) ? <X size={13} /> : <Circle size={11} />}</span>
        <div className="min-w-0 flex-1"><div className="flex items-start justify-between gap-2"><span className={running ? 'font-medium text-content-primary' : 'text-content-secondary'}>{step.label}</span>
          <span className="shrink-0 font-mono tabular-nums text-content-tertiary">{step.cached ? 'Saved result' : step.started_at ? duration(stepMs) : step.status === 'skipped' ? 'Skipped' : 'Queued'}</span></div>
          {step.started_at && <p className="mt-0.5 text-[10px] text-content-tertiary">{time(step.started_at)}{step.finished_at ? ` → ${time(step.finished_at)}` : ''}
            {step.input_words ? ` · ${step.input_words.toLocaleString()} words in` : ''}{step.output_words ? ` · ${step.output_words.toLocaleString()} words out` : ''}
            {['failed', 'cancelled'].includes(step.status) ? ` · ${step.status}` : ''}</p>}
        </div>
      </li>;
    })}</ol> : <p className="text-content-tertiary">{status === 'cancelled' ? 'Cancelled before starting.' : ['queued', 'waiting_translation'].includes(status) ? 'Waiting for the worker. Step details appear when the job starts.' : 'Step timing has not been recorded for this job.'}</p>}
    {status === 'cancelling' && <p role="status" className="text-content-secondary">Cancellation requested. Waiting for the current request to end; no further requests will start.</p>}
  </div>;
}
