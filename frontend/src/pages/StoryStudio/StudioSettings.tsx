import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { studio } from '../../api/storyStudio';
import { getAccounts } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Input } from '../../components/ui/Input';
import { Select } from '../../components/ui/Select';

export function StudioSettings() {
  const cache = useQueryClient();
  const [account, setAccount] = useState('');
  const [embeddingAccount, setEmbeddingAccount] = useState('');
  const [embedding, setEmbedding] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const status = useQuery({ queryKey: ['studio-status'], queryFn: studio.status, refetchInterval: 3000 });
  const accounts = useQuery({ queryKey: ['accounts'], queryFn: () => getAccounts().then(r => r.data) });
  async function perform(action: () => Promise<unknown>) {
    setPending(true); setError(''); setNotice('');
    try { await action(); await cache.invalidateQueries({ queryKey: ['studio-status'] }); }
    catch (e) {
      const response = e as { response?: { data?: { message?: string; detail?: string } } };
      const message = response.response?.data?.message || response.response?.data?.detail;
      setError(typeof message === 'string' ? message : 'Check the entered fields and retry.');
    } finally { setPending(false); }
  }
  return <>
    <p className="text-sm text-content-secondary">Knowledge library & AI settings</p>
    {notice && <p role="status" className="text-sm text-status-success">{notice}</p>}
    {error && <p role="alert" className="text-sm text-status-danger">{error}</p>}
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

  </>;
}
