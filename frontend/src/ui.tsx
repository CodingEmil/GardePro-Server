import { useEffect, useRef, useState, type ReactNode } from 'react';

export interface Notice { text: string; bad?: boolean; undo?: () => void }

export function Toast({ notice, onDone }: { notice: Notice; onDone: () => void }) {
  useEffect(() => {
    const id = setTimeout(onDone, notice.undo ? 8000 : 5000);
    return () => clearTimeout(id);
  }, [notice, onDone]);
  return (
    <div role="status" className="fixed inset-x-4 bottom-24 z-[10001] mx-auto flex w-fit max-w-md items-center gap-4 rounded-2xl border border-line bg-raised px-5 py-3 text-sm shadow-2xl sm:bottom-6">
      <span className={notice.bad ? 'text-danger' : ''}>{notice.text}</span>
      {notice.undo && (
        <button className="font-semibold text-accent" onClick={() => { notice.undo!(); onDone(); }}>Rückgängig</button>
      )}
    </div>
  );
}

export function Confirm({ title, text, action, onYes, onClose }: {
  title: string; text: string; action: string; onYes: () => void; onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} onClose={onClose} className="w-[min(26rem,calc(100vw-2rem))] rounded-2xl border border-line bg-surface p-6 text-text backdrop:bg-black/70">
      <h2 className="text-lg font-semibold">{title}</h2>
      <p className="mt-2 text-sm text-muted">{text}</p>
      <form method="dialog" className="mt-6 flex justify-end gap-2">
        <button className="btn">Abbrechen</button>
        <button className="btn btn-danger" onClick={onYes}>{action}</button>
      </form>
    </dialog>
  );
}

/** Runs an action, blocks double clicks and shows the result next to the button. */
export function ActionButton({ run, done, children, className = 'btn', disabled }: {
  run: () => Promise<unknown>; done?: string; children: ReactNode; className?: string; disabled?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Notice | null>(null);
  const click = async () => {
    setBusy(true);
    setResult(null);
    try {
      await run();
      if (done) setResult({ text: done });
    } catch (e) {
      setResult({ text: (e as Error).message, bad: true });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div>
      <button type="button" className={className} disabled={busy || disabled} onClick={click}>{busy ? 'Moment…' : children}</button>
      {result && <p role="status" className={`mt-2 text-sm ${result.bad ? 'text-danger' : 'text-accent'}`}>{result.text}</p>}
    </div>
  );
}
