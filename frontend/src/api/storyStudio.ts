import client from './client';

export interface StudioDraft {
  title: string;
  story: string;
  caption?: string;
  hook?: string;
  part_1?: string;
  part_2?: string;
  part_1_body?: string;
  qa?: { status: string; issues: { field?: "title" | "hook"; code: string; quote: string; reason: string; fix: string }[] };
  hook_qa?: { question: string; issue: string };
  source_matches?: { id: string; title: string; summary: string; score: number }[];
}
export interface StudioRun {
  id: string; status: string; step: string; draft_version: number; error?: string;
  payload: { workflow?: string; brief: string; language: string; target_words: number; pipeline_id?: string; pipeline_snapshot?: { id: string; name: string; language: string } };
  publication?: { draft_id: string; draft_version: number; pipeline_id: string; pipeline_name: string; wp_post_id?: string; wp_url?: string; wp_status?: string; state: string } | null;
  qa_history?: { revision: number; iteration: number; qa: StudioDraft["qa"] }[];
  usage?: { calls: number; input_tokens: number; output_tokens: number; unknown_calls: number; cached_input_tokens?: number; uncached_input_tokens?: number; cache_reported_calls?: number; cache_hit_rate?: number | null };
  revisions?: { version: number; content: StudioDraft }[];
  attempts?: { id: string; step: string; model: string; usage: Record<string, number> | null; duration_ms: number }[];
  audit?: { event: string; data: unknown; actor: string; created_at: string }[];
}
export interface StudioIndexJob {
  id: string; status: string; error?: string; mode: 'reembed' | 'rebuild';
  source_index_version?: string; embedding_model?: string; embedding_account_id?: string;
  coverage?: { techniques?: number; sources?: number };
  progress?: { phase?: string; completed_vectors?: number; total_vectors?: number; dimension?: number; started_at?: string; finished_at?: string };
  usage?: { calls: number; input_tokens: number; output_tokens: number; unknown_calls: number };
}
export interface StudioStatus {
  trace_ui_url?: string;
  settings: { account_id?: string; embedding_account_id?: string; embedding_model?: string };
  active_index_version?: string;
  active_index?: StudioIndexJob;
  library_sources?: number;
  worker?: { heartbeat?: string };
  latest_build?: StudioIndexJob;
}
const prefix = '/api/story-studio';
export const studio = {
  status: () => client.get<StudioStatus>(prefix + '/status').then(r => r.data),
  configure: (account_id: string, embedding_model: string, embedding_account_id?: string) => client.put(prefix + '/settings', { account_id, embedding_model, embedding_account_id }),
  testSettings: (account_id: string, embedding_model: string, embedding_account_id?: string) => client.post(prefix + '/settings/test', { account_id, embedding_model, embedding_account_id }),
  build: (request_id: string, target: { mode?: 'auto' | 'reembed' | 'rebuild'; embedding_account_id?: string; embedding_model?: string; source_index_version?: string } = {}) => client.post(prefix + '/index-builds', { request_id, ...target }),
  retryBuild: (id: string) => client.post(prefix + '/index-builds/' + id + '/retry', { request_id: crypto.randomUUID() }),
  runs: (page = 1) => client.get<StudioRun[]>(prefix + '/runs', { params: { page } }).then(r => r.data),
  run: (id: string) => client.get<StudioRun>(prefix + '/runs/' + id).then(r => r.data),
  start: (data: { brief: string; target_words: number; request_id: string }) =>
    client.post<StudioRun>(prefix + '/runs', data).then(r => r.data),
  saveHook: (id: string, data: { draft_version: number; hook: string; request_id: string }) =>
    client.post<StudioRun>(prefix + '/runs/' + id + '/hook', data).then(r => r.data),
  finalize: (id: string, data: { draft_version: number; request_id: string }) =>
    client.post<StudioRun>(prefix + '/runs/' + id + '/finalize', data).then(r => r.data),
  distribution: (id: string, version: number) => client.get<StudioDistribution>(prefix + '/runs/' + id + '/distribution', { params: { draft_version: version } }).then(r => r.data),
  distribute: (id: string, data: { draft_version: number; pipeline_ids: string[]; translation_account_id: string; action: 'translate' | 'translate_publish'; request_id: string }) =>
    client.post<StudioDistribution>(prefix + '/runs/' + id + '/distribution', data).then(r => r.data),
  cancelDistribution: (id: string, version: number, request_id: string) => client.post(prefix + '/runs/' + id + '/distribution/cancel', { draft_version: version, request_id }),
  cancelTranslation: (id: string, request_id: string) => client.post(prefix + '/translations/' + id + '/cancel', { request_id }),
  cancelDelivery: (id: string, request_id: string) => client.post(prefix + '/deliveries/' + id + '/cancel', { request_id }),
  retryTranslation: (id: string, request_id: string) => client.post(prefix + '/translations/' + id + '/retry', { request_id }),
  publishDelivery: (id: string, request_id: string) => client.post(prefix + '/deliveries/' + id + '/publish', { request_id }),
  updateDelivery: (id: string, request_id: string) => client.post(prefix + '/deliveries/' + id + '/update', { request_id }),
  reconcile: (id: string, post_id: number, request_id: string) => client.post(prefix + '/deliveries/' + id + '/reconcile', { post_id, request_id }),
  review: (id: string, data: { decision: string; note: string; draft_version: number; request_id: string }) =>
    client.post(prefix + '/runs/' + id + '/reviews', data),
  publish: (id: string, data: { draft_version: number; pipeline_id?: string; request_id: string }) =>
    client.post<StudioRun>(prefix + '/runs/' + id + '/publish', data),
  retry: (id: string, request_id: string = crypto.randomUUID()) => client.post(prefix + '/runs/' + id + '/retry', { request_id }),
};


export interface DistributionUsage {
  calls: number; input_tokens: number; output_tokens: number; cached_input_tokens: number; unknown_calls: number;
}
export interface StudioTranslation {
  id: string; language: string; status: string; error?: string;
  account_id: string; model: string; content: Partial<StudioDraft>; progress: StudioJobProgress; usage: DistributionUsage;
}
export interface StudioDelivery {
  id: string; translation_id: string; pipeline_id: string; pipeline_name: string; language: string;
  status: string; error?: string; progress: StudioJobProgress; auto_publish: boolean; requires_update: boolean; wp_url?: string; wp_post_id?: string; wp_status?: string;
}
export interface StudioDistribution {
  run_id: string; draft_version: number; latest_version: number; source_title: string; source_language: string;
  source_hash: string; translations: StudioTranslation[]; deliveries: StudioDelivery[]; translation_usage: DistributionUsage;
}


export interface StudioJobProgress {
  started_at?: string; finished_at?: string | null; duration_ms?: number;
  source_words?: number; output_words?: number; completed_source_words?: number; current_step?: string;
  steps?: { id: string; label: string; status: string; started_at?: string; finished_at?: string | null;
    duration_ms?: number; input_words?: number; output_words?: number; cached?: boolean }[];
}
