import { Check, CheckCheck, CheckSquare, Download, Heart, Play, RotateCcw, Trash2, X } from 'lucide-react';
import { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import { call, labels, takenAt, useMedia, type Action, type MediaItem, type Status } from './api';
import { Confirm, type Notice } from './ui';

const Viewer = lazy(() => import('./Viewer'));

const FIXED: [string, (i: MediaItem) => boolean][] = [
  ['Alle', () => true],
  ['Neu', i => i.is_new],
  ['Favoriten', i => i.is_favorite],
  ['Videos', i => i.type === 'video'],
];

const FEW_TAGS = 4; // shown on phones until "weitere" is tapped

const dayName = (key: string) => {
  const day = new Date(`${key}T00:00`);
  const today = new Date();
  const diff = Math.round((new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime() - day.getTime()) / 864e5);
  if (diff === 0) return 'Heute';
  if (diff === 1) return 'Gestern';
  return day.toLocaleDateString('de-DE', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
};

function Tile({ item, selected, selecting, onClick }: {
  item: MediaItem; selected: boolean; selecting: boolean; onClick: (e: React.MouseEvent) => void;
}) {
  const [broken, setBroken] = useState(false);
  const time = takenAt(item).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
  const names = labels(item);
  return (
    <button onClick={onClick} aria-pressed={selecting ? selected : undefined}
      aria-label={`${item.type === 'video' ? 'Video' : 'Foto'} ${time}${names.length ? `, ${names.join(', ')}` : ''}`}
      className={`group relative aspect-[4/3] overflow-hidden rounded-xl bg-surface text-left ${selected ? 'outline-3 -outline-offset-3 outline-accent' : ''}`}>
      {broken
        ? <span className="absolute inset-0 grid place-items-center text-xs text-muted">Keine Vorschau</span>
        : <img src={`/thumbnail/${item.id}`} alt="" loading="lazy" decoding="async" onError={() => setBroken(true)}
            className="size-full object-cover transition-transform duration-300 group-hover:scale-[1.03]" />}
      {item.type === 'video' && (
        <span className="absolute inset-0 grid place-items-center">
          <span className="grid size-11 place-items-center rounded-full bg-black/55"><Play size={20} fill="white" className="ml-0.5 text-white" /></span>
        </span>
      )}
      <span className="absolute inset-x-0 bottom-0 flex items-end gap-1.5 bg-gradient-to-t from-black/75 to-transparent p-2.5 pt-8 text-xs text-white">
        <span className="tabular-nums">{time}</span>
        {names.map(n => <span key={n} className="truncate rounded-md bg-white/20 px-1.5 py-0.5 text-[11px] leading-none">{n}</span>)}
        {item.is_favorite && <Heart size={14} fill="currentColor" className="ml-auto shrink-0 text-danger" />}
      </span>
      {selecting
        ? <span className={`absolute top-2 left-2 grid size-6 place-items-center rounded-full border-2 ${selected ? 'border-accent bg-accent text-bg' : 'border-white bg-black/40'}`}>{selected && <Check size={14} strokeWidth={3} />}</span>
        : item.is_new && <span className="absolute top-2 left-2 rounded-md bg-accent px-1.5 py-0.5 text-[10px] font-bold text-bg">NEU</span>}
    </button>
  );
}

export default function Gallery({ trash, status, notify }: { trash: boolean; status: Status | null; notify: (n: Notice) => void }) {
  const { items, error, act } = useMedia(trash, status?.revision);
  const [filter, setFilter] = useState('Alle');
  const [selected, setSelected] = useState<Set<number> | null>(null); // null = not selecting
  const [anchor, setAnchor] = useState<number | null>(null);
  const [opened, setOpened] = useState<{ ids: number[]; start: number } | null>(null);
  const [allFilters, setAllFilters] = useState(false);
  const [purging, setPurging] = useState<number[] | null>(null);

  // The back button of the phone closes the viewer instead of leaving the page
  useEffect(() => {
    if (!opened) return;
    const close = () => setOpened(null);
    addEventListener('popstate', close);
    return () => removeEventListener('popstate', close);
  }, [opened]);

  const open = (ids: number[], start: number) => {
    history.pushState(null, '');
    setOpened({ ids, start });
  };

  // Links in push messages look like #bild=123
  useEffect(() => {
    const follow = () => {
      const id = Number(location.hash.match(/^#bild=(\d+)$/)?.[1]);
      if (trash || !items?.some(i => i.id === id)) return; // maybe not loaded yet, runs again with the next items
      history.replaceState(null, '', '#galerie');
      open(items.map(i => i.id), id);
    };
    follow();
    addEventListener('hashchange', follow);
    return () => removeEventListener('hashchange', follow);
  }, [items, trash]);

  const tags = useMemo(() => {
    const count = new Map<string, number>();
    for (const i of items ?? []) for (const l of labels(i)) count.set(l, (count.get(l) ?? 0) + 1);
    return [...count].sort((a, b) => b[1] - a[1]);
  }, [items]);

  const shown = useMemo(() => {
    const test = FIXED.find(([name]) => name === filter)?.[1] ?? ((i: MediaItem) => i.tags.some(t => t.label === filter));
    return (items ?? []).filter(test);
  }, [items, filter]);

  const days = useMemo(() => [...Map.groupBy(shown, i => i.taken_at.slice(0, 10))], [shown]);

  const run = async (action: Action, ids: number[]) => {
    try {
      await act(action, ids);
      const what = ids.length === 1 ? '1 Aufnahme' : `${ids.length} Aufnahmen`;
      if (action === 'trash') notify({ text: `${what} im Papierkorb`, undo: () => call('/api/media', { action: 'restore', ids }).catch(e => notify({ text: e.message, bad: true })) });
      if (action === 'restore') notify({ text: `${what} wiederhergestellt` });
      if (action === 'purge') notify({ text: `${what} endgültig gelöscht` });
    } catch (e) {
      notify({ text: (e as Error).message, bad: true });
    }
  };

  const click = (e: React.MouseEvent, item: MediaItem) => {
    if (!selected) return open(shown.map(i => i.id), item.id);
    const next = new Set(selected);
    if (e.shiftKey && anchor !== null) {
      const [a, b] = [shown.findIndex(i => i.id === anchor), shown.findIndex(i => i.id === item.id)].sort((x, y) => x - y);
      if (a >= 0) shown.slice(a, b + 1).forEach(i => next.add(i.id));
    } else if (!next.delete(item.id)) next.add(item.id);
    setAnchor(item.id);
    setSelected(next);
  };

  const bulk = (action: Action) => { run(action, [...selected!]); setSelected(null); };

  if (!items) return <p className="py-24 text-center text-muted">{error || 'Lade Bilder…'}</p>;

  const chip = (name: string, count: number, extra = false) => (
    <button key={name} onClick={() => { setFilter(name); setSelected(s => s && new Set()); }} aria-pressed={filter === name}
      className={`shrink-0 rounded-full border px-3.5 py-2 text-sm transition-colors sm:py-1.5 ${extra && !allFilters && filter !== name ? 'max-sm:hidden' : ''} ${filter === name ? 'border-accent bg-accent font-medium text-bg' : 'border-line text-muted hover:text-text'}`}>
      {name} <span className="tabular-nums opacity-70">{count}</span>
    </button>
  );

  return (
    <>
      <div className="flex items-start gap-3 py-4">
        <div className="flex flex-1 flex-wrap gap-2 py-1">
          {trash
            ? <p className="text-sm text-muted">{items.length ? `${items.length} Aufnahmen` : ''}</p>
            : <>
                {FIXED.map(([name, test]) => chip(name, items.filter(test).length))}
                {tags.length > 0 && <span className="mx-1 w-px shrink-0 bg-line" />}
                {tags.map(([name, count], n) => chip(name, count, n >= FEW_TAGS))}
                {tags.length > FEW_TAGS && (
                  <button className="px-2 py-2 text-sm text-accent sm:hidden" aria-expanded={allFilters} onClick={() => setAllFilters(!allFilters)}>
                    {allFilters ? 'Weniger' : `${tags.length - FEW_TAGS} weitere`}
                  </button>
                )}
              </>}
        </div>
        {filter === 'Neu' && shown.length > 0 && !selected && (
          <button className="btn shrink-0 max-sm:px-3" aria-label="Alle gesehen" title="Alle gesehen" onClick={() => run('seen', shown.map(i => i.id))}>
            <CheckCheck size={18} className="sm:hidden" /><span className="max-sm:hidden">Alle gesehen</span>
          </button>
        )}
        {trash && items.length > 0 && !selected && (
          <button className="btn btn-danger shrink-0" onClick={() => setPurging(items.map(i => i.id))}>Leeren</button>
        )}
        {shown.length > 0 && !selected && (
          <button className="btn shrink-0 px-3" onClick={() => setSelected(new Set())} aria-label="Auswählen" title="Auswählen"><CheckSquare size={18} /></button>
        )}
      </div>

      {shown.length === 0 && (
        <p className="py-24 text-center text-muted">
          {trash ? 'Der Papierkorb ist leer.' : items.length ? 'Keine Aufnahmen mit diesem Filter.' : 'Noch keine Aufnahmen. Starte oben rechts einen Sync.'}
        </p>
      )}

      {days.map(([day, list]) => (
        <section key={day} className="day pb-8">
          <h2 className="mb-3 flex items-baseline gap-2 font-semibold">{dayName(day)} <span className="text-sm font-normal text-muted">{list.length}</span></h2>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-[repeat(auto-fill,minmax(230px,1fr))] sm:gap-3">
            {list.map(i => <Tile key={i.id} item={i} selecting={!!selected} selected={!!selected?.has(i.id)} onClick={e => click(e, i)} />)}
          </div>
        </section>
      ))}

      {selected && (
        <div className="fixed inset-x-4 bottom-20 z-40 mx-auto flex w-fit items-center gap-2 rounded-2xl border border-line bg-raised p-2 pl-5 shadow-2xl sm:bottom-6">
          <span className="mr-2 text-sm whitespace-nowrap tabular-nums">{selected.size} gewählt</span>
          {trash
            ? <>
                <button className="btn px-3" disabled={!selected.size} onClick={() => bulk('restore')} aria-label="Wiederherstellen" title="Wiederherstellen"><RotateCcw size={18} /></button>
                <button className="btn btn-danger px-3" disabled={!selected.size} onClick={() => setPurging([...selected])} aria-label="Endgültig löschen" title="Endgültig löschen"><Trash2 size={18} /></button>
              </>
            : <>
                <button className="btn px-3" disabled={!selected.size} onClick={() => bulk('favorite')} aria-label="Zu Favoriten" title="Zu Favoriten"><Heart size={18} /></button>
                <button className="btn px-3" disabled={!selected.size} aria-label="Als ZIP herunterladen" title="Als ZIP herunterladen"
                  onClick={() => { location.href = `/api/media/zip?ids=${[...selected].join(',')}`; setSelected(null); }}><Download size={18} /></button>
                <button className="btn btn-danger px-3" disabled={!selected.size} onClick={() => bulk('trash')} aria-label="In den Papierkorb" title="In den Papierkorb"><Trash2 size={18} /></button>
              </>}
          <button className="grid size-10 place-items-center text-muted hover:text-text" onClick={() => setSelected(null)} aria-label="Auswahl beenden"><X size={18} /></button>
        </div>
      )}

      {purging && (
        <Confirm title="Endgültig löschen?" action="Löschen" onClose={() => setPurging(null)}
          text={`${purging.length} ${purging.length === 1 ? 'Datei wird' : 'Dateien werden'} vom Pi und beim nächsten Sync auch von der Kamera gelöscht. Das lässt sich nicht rückgängig machen. Die neueste Aufnahme bleibt auf der Kamera, bis eine neuere da ist.`}
          onYes={() => { run('purge', purging); setSelected(null); }} />
      )}

      {opened && (
        <Suspense>
          <Viewer items={items} ids={opened.ids} start={opened.start} trash={trash} faces={!!status?.faces} notify={notify} run={run} onClose={() => history.back()} />
        </Suspense>
      )}
    </>
  );
}
