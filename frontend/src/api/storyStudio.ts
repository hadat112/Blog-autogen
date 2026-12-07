import client from './client';

export interface StudioDraft {
  title: string;
  story: string;
  caption?: string;
  hook?: string;
  part_1?: string;
  part_2?: string;
  qa?: { status: string; issues: { field?: "title" | "hook"; code: string; quote: string; reason: string; fix: string }[] };
  hook_qa?: { question: string; issue: string };
  source_matches?: { id: string; title: string; summary: string; score: number }[];
}
export interface StudioRun {
  id: string; status: string; step: string; draft_version: number; error?: string;
  payload: { brief: string; language: string; target_words: number; pipeline_id?: string; pipeline_snapshot?: { id: string; name: string; language: string } };
  publication?: { draft_id: string; draft_version: number; pipeline_id: string; pipeline_name: string; wp_post_id?: string; wp_url?: string; wp_status?: string; state: string } | null;
  qa_history?: { revision: number; iteration: number; qa: StudioDraft["qa"] }[];
  usage?: { calls: number; input_tokens: number; output_tokens: number; unknown_calls: number; cached_input_tokens?: number; uncached_input_tokens?: number; cache_reported_calls?: number; cache_hit_rate?: number | null };
  revisions?: { version: number; content: StudioDraft }[];
  attempts?: { id: string; step: string; model: string; usage: Record<string, number> | null; duration_ms: number }[];
  audit?: { event: string; data: unknown; actor: string; created_at: string }[];
}
export interface StudioStatus {
  trace_ui_url?: string;
  settings: { account_id?: string; embedding_account_id?: string; embedding_model?: string };
  active_index_version?: string;
  worker?: { heartbeat?: string };
  latest_build?: { id: string; status: string; error?: string; coverage?: { techniques?: number; sources?: number } };
}
const prefix = '/api/story-studio';
export const studio = {
  status: () => client.get<StudioStatus>(prefix + '/status').then(r => r.data),
  configure: (account_id: string, embedding_model: string, embedding_account_id?: string) => client.put(prefix + '/settings', { account_id, embedding_model, embedding_account_id }),
  testSettings: (account_id: string, embedding_model: string, embedding_account_id?: string) => client.post(prefix + '/settings/test', { account_id, embedding_model, embedding_account_id }),
  build: (request_id: string) => client.post(prefix + '/index-builds', { request_id }),
  retryBuild: (id: string) => client.post(prefix + '/index-builds/' + id + '/retry', { request_id: crypto.randomUUID() }),
  runs: (page = 1) => client.get<StudioRun[]>(prefix + '/runs', { params: { page } }).then(r => r.data),
  run: (id: string) => client.get<StudioRun>(prefix + '/runs/' + id).then(r => r.data),
  start: (data: { brief: string; pipeline_id: string; target_words: number; request_id: string }) =>
    client.post<StudioRun>(prefix + '/runs', data).then(r => r.data),
  review: (id: string, data: { decision: string; note: string; draft_version: number; request_id: string }) =>
    client.post(prefix + '/runs/' + id + '/reviews', data),
  publish: (id: string, data: { draft_version: number; pipeline_id?: string; request_id: string }) =>
    client.post<StudioRun>(prefix + '/runs/' + id + '/publish', data),
  retry: (id: string, request_id: string = crypto.randomUUID()) => client.post(prefix + '/runs/' + id + '/retry', { request_id }),
};
