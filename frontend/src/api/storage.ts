import client from './client';

export type CleanupCategory = 'workflow_intermediates' | 'job_logs' | 'unused_indexes' | 'old_jobs' | 'published_draft_bodies' | 'failed_drafts';
export interface CleanupPolicy {
  older_than_days: number;
  keep_newest: number;
  max_records: number;
  max_stored_jobs: number;
  max_full_successful_drafts: number;
  max_failed_drafts: number;
  automatic_retention: boolean;
  categories: CleanupCategory[];
}
export interface CleanupSummary {
  total_records: number;
  estimated_bytes: number;
  categories: { category: CleanupCategory; records: number; estimated_bytes: number }[];
}
export type CleanupOperation = 'clear_intermediates' | 'clear_logs' | 'delete_job' | 'delete_index' | 'compress_body' | 'delete_failed_draft';
export interface CleanupPreviewItem {
  record_id: string;
  category: CleanupCategory;
  title: string;
  operation: CleanupOperation;
  occurred_at: string;
  estimated_bytes: number;
  changes: { kind: string; count: number }[];
  retained: string[];
}
export interface CleanupPreview extends CleanupSummary {
  token: string; expires_at: string; items: CleanupPreviewItem[];
  mode: 'retention' | 'age_only'; older_than_days: number;
  requires_failed_confirmation: boolean;
}
export interface CleanupResult extends CleanupSummary { backup_path: string; completed_at: string }
export interface StorageInfo {
  size_bytes: number | null;
  free_bytes: number | null;
  wal_bytes: number;
  checkpoint_bytes: number;
  backup_bytes: number;
  backup_count: number;
  tables: { name: string; size_bytes: number }[];
  cleanup_available: boolean;
  policy: CleanupPolicy;
  last_cleanup: CleanupResult | null;
}
const prefix = '/settings/storage';
export const storage = {
  info: () => client.get<StorageInfo>(prefix).then(r => r.data),
  savePolicy: (policy: CleanupPolicy) => client.put<CleanupPolicy>(prefix + '/policy', policy).then(r => r.data),
  preview: (policy: CleanupPolicy) => client.post<CleanupPreview>(prefix + '/preview', policy).then(r => r.data),
  previewByAge: (older_than_days: number, include_failed = false) => client.post<CleanupPreview>(prefix + '/preview-by-age', { older_than_days, ...(include_failed ? { include_failed: true } : {}) }).then(r => r.data),
  clean: (token: string, confirm_failed_deletion = false) => client.post<CleanupResult>(prefix + '/cleanup', { token, ...(confirm_failed_deletion ? { confirm_failed_deletion: true } : {}) }).then(r => r.data),
};
