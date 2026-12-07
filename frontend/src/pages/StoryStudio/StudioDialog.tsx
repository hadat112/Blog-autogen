import { useEffect, useId, useRef, type ReactNode } from 'react';
import { X } from 'lucide-react';
import { Button } from '../../components/ui/Button';

export function StudioDialog({ title, onClose, children }: {
  title: string; onClose: () => void; children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const opener = useRef(document.activeElement instanceof HTMLElement ? document.activeElement : null);
  const titleId = useId();
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => { element.close(); opener.current?.focus({ preventScroll: true }); };
  }, []);
  return <dialog ref={dialog} aria-labelledby={titleId} onCancel={event => { event.preventDefault(); onClose(); }}
    className="m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-xl rounded-2xl border border-border-default bg-surface p-0 text-content-primary shadow-xl backdrop:bg-black/40"
    onClick={event => {
      if (event.target !== event.currentTarget) return;
      const bounds = event.currentTarget.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) onClose();
    }}>
    <header className="flex items-center justify-between border-b border-border-default px-5 py-3">
      <h2 id={titleId} className="font-semibold">{title}</h2>
      <Button variant="ghost" size="icon" aria-label={`Close ${title}`} onClick={onClose}><X size={18} /></Button>
    </header>
    <div className="max-h-[calc(85dvh-64px)] space-y-4 overflow-y-auto overscroll-contain p-5">{children}</div>
  </dialog>;
}
