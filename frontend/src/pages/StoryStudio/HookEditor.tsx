import { Button } from '../../components/ui/Button';
import { CopyButton } from '../../components/ui/CopyButton';
import { Textarea } from '../../components/ui/Textarea';

export function HookEditor({ value, onChange, onSave, dirty, disabled }: {
  value: string; onChange: (value: string) => void; onSave: () => void; dirty: boolean; disabled: boolean;
}) {
  return <section aria-label="Hook editor" className="space-y-3 rounded-2xl border border-accent/25 bg-accent/5 p-4">
    <div className="flex items-center justify-between gap-3">
      <div><h2 className="text-sm font-semibold">Opening hook</h2><p className="mt-1 text-xs text-content-secondary">Edit here, or ask AI for a hook revision below.</p></div>
      <CopyButton label="Copy hook" value={value} />
    </div>
    <Textarea aria-label="Opening hook" rows={5} value={value} disabled={disabled}
      onChange={event => onChange(event.currentTarget.value)} className="max-h-72 resize-y bg-surface text-[16px] leading-7" />
    <div className="flex items-center justify-between gap-3">
      <p role="status" className="text-xs text-content-secondary">{dirty ? 'Unsaved changes · saving uses no AI tokens' : 'Saved hook · body stays unchanged'}</p>
      <Button type="button" size="sm" variant="outline" disabled={disabled || !dirty || !value.trim()} onClick={onSave}>Save hook</Button>
    </div>
  </section>;
}
