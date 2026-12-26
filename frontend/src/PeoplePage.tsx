import { SkipForward, Undo2, UserPlus, UserX } from 'lucide-react';
import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { call, get, type Person } from './api';
import type { Notice } from './ui';

interface Todo { id: number; tag: number; taken_at: string; box: [number, number, number, number] }

const key = (t: Todo) => `${t.id}-${t.tag}`;
// The box is part of the address, so a new analysis is not hidden by the browser's cache
const portrait = (t: Todo) => `/person/${t.id}/${t.tag}?${t.box.join()}`;

export default function PeoplePage({ notify }: { notify: (n: Notice) => void }) {
  const [todo, setTodo] = useState<Todo[] | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [current, setCurrent] = useState<Todo | null>(null); // stays until answered, whatever the server finds meanwhile
  const [done, setDone] = useState<Todo[]>([]);
  const [skipped] = useState(() => new Set<string>());
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState('');
  const [whole, setWhole] = useState(false);
  const [loaded, setLoaded] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const show = (next: Todo | null) => { setCurrent(next); setWhole(false); setAdding(false); setName(''); };
  const next = useCallback(async () => {
    const [list, known] = await Promise.all([get<Todo[]>('/api/people/todo'), get<Person[]>('/api/people')]);
    setTodo(list);
    setPeople(known.sort((a, b) => b.photos - a.photos));
    show(list.find(t => !skipped.has(key(t))) ?? null);
  }, [skipped]);
  useEffect(() => { next().catch(e => setError(e.message)); }, [next]);

  const upcoming = todo?.filter(t => !skipped.has(key(t)) && (!current || key(t) !== key(current))) ?? [];

  const answer = async (value: string) => {
    if (!current || busy) return;
    setBusy(true);
    try {
      await call('/api/people', { media_id: current.id, tag: current.tag, name: value });
      setDone(d => [...d, current]);
      await next();
    } catch (e) {
      notify({ text: (e as Error).message, bad: true });
    } finally {
      setBusy(false);
    }
  };
  const skip = () => {
    if (!current) return;
    skipped.add(key(current));
    setDone(d => [...d, current]);
    show(upcoming[0] ?? null);
  };
  const back = () => {
    const last = done.at(-1)!;
    skipped.delete(key(last));
    setDone(done.slice(0, -1));
    show(last);
  };
  const add = (e: FormEvent) => { e.preventDefault(); if (name.trim()) answer(name.trim()); };

  if (!todo) return <p className="py-24 text-center text-muted">{error || 'Lade…'}</p>;
  const undo = <button type="button" className="btn flex-1 px-2" disabled={busy || !done.length} onClick={back}><Undo2 size={18} /> Zurück</button>;
  if (!current) return (
    <div className="mx-auto max-w-sm space-y-6 py-24 text-center text-muted">
      <p>{skipped.size ? `Durch. ${skipped.size} übersprungen.` : 'Alle Menschen sind zugeordnet.'}</p>
      <div className="flex gap-2">
        {undo}
        {skipped.size > 0 && <button type="button" className="btn flex-1" onClick={() => { skipped.clear(); next().catch(e => notify({ text: e.message, bad: true })); }}>Übersprungene zeigen</button>}
      </div>
    </div>
  );

  // On phones exactly the space between header and navigation, so the names are always under the thumb
  return (
    <div className="mx-auto flex -mb-4 h-[calc(100dvh-9rem-env(safe-area-inset-bottom))] min-h-96 max-w-xl flex-col gap-2.5 pt-3 sm:mb-0 sm:h-[calc(100dvh-7rem)]">
      <div className="flex items-baseline justify-between gap-3">
        <h1 className="font-semibold">Wer ist das?</h1>
        <p className="text-sm text-muted tabular-nums">
          {new Date(current.taken_at.replace(' ', 'T')).toLocaleString('de-DE', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })} · noch {upcoming.length + 1}
        </p>
      </div>
      <button type="button" className="relative min-h-0 flex-1 overflow-hidden rounded-2xl bg-surface" onClick={() => setWhole(!whole)} aria-label={whole ? 'Nur die Person zeigen' : 'Ganzes Bild zeigen'}>
        <img key={key(current)} src={whole ? `/preview/${current.id}` : portrait(current)} alt="" onLoad={() => setLoaded(key(current))}
          className={`absolute inset-0 size-full object-contain ${loaded === key(current) ? '' : 'opacity-0'}`} />
        {loaded !== key(current) && <span className="absolute inset-0 grid place-items-center text-sm text-muted">Lade Bild…</span>}
        <span className="absolute right-2 bottom-2 rounded-md bg-black/60 px-2 py-1 text-xs text-white">{whole ? 'Nur Person' : 'Ganzes Bild'}</span>
      </button>
      {/* one ahead, the Pi needs a moment for each */}
      {loaded === key(current) && upcoming[0] && <link rel="preload" as="image" href={portrait(upcoming[0])} />}

      <div className="grid max-h-[40%] shrink-0 grid-cols-3 gap-2 overflow-y-auto">
        {people.map(p => <button key={p.name} type="button" className="btn min-w-0 px-2" disabled={busy} onClick={() => answer(p.name)}><span className="truncate">{p.name}</span></button>)}
        {adding
          ? <form className="col-span-3 flex gap-2" onSubmit={add}>
              <input className="input min-w-0 flex-1" autoFocus value={name} maxLength={40} aria-label="Neuer Name" placeholder="Neuer Name" autoComplete="off" autoCapitalize="words" enterKeyHint="done" onChange={e => setName(e.target.value)} />
              <button className="btn btn-primary" disabled={busy || !name.trim()}>Speichern</button>
            </form>
          : <button type="button" className={`btn border-accent/50 px-2 text-accent ${['col-span-3', 'col-span-2', ''][people.length % 3]}`} disabled={busy} onClick={() => setAdding(true)}><UserPlus size={18} /> Neuer Name</button>}
      </div>
      <div className="flex shrink-0 gap-2">
        {undo}
        <button type="button" className="btn flex-1 px-2" disabled={busy} onClick={() => answer('')}><UserX size={18} /> Unbekannt</button>
        <button type="button" className="btn flex-1 px-2" disabled={busy} onClick={skip}><SkipForward size={18} /> Weiter</button>
      </div>
    </div>
  );
}
