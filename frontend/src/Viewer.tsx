import { ChevronLeft, Download, Heart, Pencil, RotateCcw, ScanSearch, Trash2 } from 'lucide-react';
import PhotoSwipe from 'photoswipe';
import 'photoswipe/style.css';
import { useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { bytes, call, get, isPerson, takenAt, type Action, type MediaItem, type Person } from './api';
import type { Notice } from './ui';

/** Follows the picture on screen, including zoom and swipe. */
function Boxes({ item, viewer, onName }: { item: MediaItem; viewer: RefObject<PhotoSwipe | null>; onName?: (tag: number) => void }) {
  const [rect, setRect] = useState({ x: 0, y: 0, w: 0, h: 0 });
  useEffect(() => {
    let frame = 0;
    const follow = () => {
      const img = viewer.current?.currSlide?.content.element;
      if (img instanceof HTMLImageElement) {
        const { left: x, top: y, width: w, height: h } = img.getBoundingClientRect();
        setRect(old => old.x === x && old.y === y && old.w === w && old.h === h ? old : { x, y, w, h });
      }
      frame = requestAnimationFrame(follow);
    };
    follow();
    return () => cancelAnimationFrame(frame);
  }, [viewer]);
  return (
    <div className="absolute inset-0 overflow-hidden">
      {rect.w > 0 && item.tags.map((tag, n) => {
        const { label, confidence, box, by } = tag;
        if (!box) return null;
        const place = `absolute rounded-md bg-accent px-1.5 text-xs font-medium whitespace-nowrap text-bg ${box[0] > 0.7 ? 'right-0' : 'left-0'} ${box[1] > 0.06 ? 'bottom-full mb-1' : 'top-1 mx-1'}`;
        return (
          <div key={n} className="absolute rounded-md border-2 border-accent/90"
            style={{ left: rect.x + box[0] * rect.w, top: rect.y + box[1] * rect.h, width: (box[2] - box[0]) * rect.w, height: (box[3] - box[1]) * rect.h }}>
            {onName && isPerson(tag)
              ? <button type="button" className={`${place} flex items-center gap-1 py-1.5`} aria-label={`${label}, Namen ändern`} onClick={() => onName(n)}>{label} <Pencil size={12} /></button>
              : <span className={`${place} py-0.5`}>{label}{!by && confidence != null && ` ${Math.round(confidence * 100)} %`}</span>}
          </div>
        );
      })}
    </div>
  );
}

function NameDialog({ item, tag, notify, onClose }: { item: MediaItem; tag: number; notify: (n: Notice) => void; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const known = item.tags[tag]?.by ? item.tags[tag].label : '';
  const [name, setName] = useState(known === 'Mensch' ? '' : known);
  const [people, setPeople] = useState<Person[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    dialog.current?.showModal();
    get<Person[]>('/api/people').then(setPeople).catch(() => {});
  }, []);
  const save = async (value: string) => {
    setBusy(true);
    try {
      const { face } = await call<{ face: boolean }>('/api/people', { media_id: item.id, tag, name: value });
      notify({ text: !value ? 'Als unbekannt gespeichert' : face ? `${value} gespeichert, der Pi sucht jetzt in allen Fotos` : `${value} gespeichert. Hier ist kein Gesicht zu erkennen, benenne dafür noch ein anderes Bild.` });
      dialog.current?.close();
    } catch (e) {
      notify({ text: (e as Error).message, bad: true });
      setBusy(false);
    }
  };
  return (
    // The viewer must not turn pages or close on keys typed here
    <dialog ref={dialog} onClose={onClose} onKeyDown={e => e.stopPropagation()} aria-label="Wer ist das?"
      className="pointer-events-auto m-auto w-[min(26rem,calc(100vw-2rem))] rounded-2xl border border-line bg-surface p-6 text-text backdrop:bg-black/70">
      <h2 className="text-lg font-semibold">Wer ist das?</h2>
      <form className="mt-4 space-y-4" onSubmit={e => { e.preventDefault(); if (name.trim()) save(name.trim()); }}>
        {people.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {people.map(p => <button key={p.name} type="button" className="btn" disabled={busy} onClick={() => save(p.name)}>{p.name}</button>)}
          </div>
        )}
        <input className="input" value={name} maxLength={40} aria-label="Name" placeholder="Name" autoComplete="off" onChange={e => setName(e.target.value)} />
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn" onClick={() => dialog.current?.close()}>Abbrechen</button>
          <button type="button" className="btn" disabled={busy} onClick={() => save('')}>Unbekannt</button>
          <button className="btn btn-primary" disabled={busy || !name.trim()}>{busy ? 'Moment…' : 'Speichern'}</button>
        </div>
      </form>
    </dialog>
  );
}

const PREVIEW_WIDTH = 1600;

const slide = (i: MediaItem) => i.type === 'photo'
  // The browser takes the small preview and switches to the original once zoomed in.
  // shortcut: assumes 16:9 photos, store real sizes if a camera with another format is added
  ? { src: `/preview/${i.id}`, srcset: `/preview/${i.id} ${PREVIEW_WIDTH}w, /media/${i.filename} 7680w`, msrc: `/thumbnail/${i.id}`, width: 7680, height: 4320 }
  : { html: `<div class="viewer-video"><video src="/media/${i.filename}" poster="/preview/${i.id}" preload="none" controls muted playsinline></video></div>` };

type Content = { element?: HTMLElement };
const videoOf = (content?: Content) => content?.element?.querySelector('video');

export default function Viewer({ items, ids, start, trash, faces, notify, run, onClose }: {
  items: MediaItem[]; ids: number[]; start: number; trash: boolean; faces: boolean; notify: (n: Notice) => void; run: (a: Action, ids: number[]) => void; onClose: () => void;
}) {
  const [boxes, setBoxes] = useState(true);
  const [naming, setNaming] = useState<{ item: MediaItem; tag: number } | null>(null);
  const [host, setHost] = useState<HTMLElement | null>(null); // our buttons live inside PhotoSwipe, so they fade and hide with it
  const viewer = useRef<PhotoSwipe>(null);

  // Opened list stays fixed, otherwise "Neu" would shrink while you page through it
  const list = useMemo(() => {
    const byId = new Map(items.map(i => [i.id, i]));
    return ids.flatMap(id => byId.get(id) ?? []);
  }, [items, ids]);
  const [index, setIndex] = useState(() => list.findIndex(i => i.id === start));
  const item = list[Math.min(index, list.length - 1)];

  // Starts again at the same place when an item leaves or returns to the list
  const present = list.map(i => i.id).join();
  useEffect(() => {
    if (!list.length) return onClose();
    let replaced = false;
    const pswp = new PhotoSwipe({
      dataSource: list.map(slide), index: Math.min(index, list.length - 1),
      loop: false, wheelToZoom: true, bgOpacity: 1, showHideAnimationType: viewer.current ? 'none' : 'fade',
      zoom: false, close: false, counter: false, arrowPrevTitle: 'Zurück', arrowNextTitle: 'Weiter',
      errorMsg: 'Das Bild lässt sich nicht laden',
      // Double tap fills the screen, on an upright phone that is almost four times the size
      secondaryZoomLevel: z => Math.max(z.fit * 2.5, z.fill),
      maxZoomLevel: z => Math.max(z.fit * 4, z.fill, 1.5 / devicePixelRatio),
    });
    viewer.current = pswp;
    // Phones have so many pixels that they would load the original of every picture without zooming
    pswp.addFilter('srcsetSizesWidth', width => width < 1000 ? Math.min(width, PREVIEW_WIDTH / devicePixelRatio) : width);
    pswp.on('uiRegister', () => pswp.ui?.registerElement({ name: 'panel', appendTo: 'root', onInit: setHost }));
    pswp.on('change', () => setIndex(pswp.currIndex));
    const play = (content?: Content) => { videoOf(content)?.play().catch(() => {}); };
    pswp.on('contentActivate', ({ content }) => play(content));
    // The first one is only put on the page after the fade-in and cannot start before that
    pswp.on('appendHeavyContent', ({ slide }) => { if (slide.isActive) play(slide.content); });
    pswp.on('contentDeactivate', ({ content }) => videoOf(content)?.pause());
    pswp.on('pointerDown', e => { // dragging the video's own time line must not turn the page
      const video = videoOf(pswp.currSlide?.content);
      if (video && e.originalEvent.target === video && e.originalEvent.clientY > video.getBoundingClientRect().bottom - 70) e.preventDefault();
    });
    pswp.on('destroy', () => { if (!replaced) onClose(); });
    pswp.init();
    return () => {
      replaced = true;
      // PhotoSwipe ignores destroy() while it is still fading in
      if (pswp.opener.isOpen) pswp.destroy();
      else pswp.on('openingAnimationEnd', () => pswp.destroy());
    };
  }, [present]); // eslint-disable-line

  useEffect(() => {
    if (item?.is_new && !trash) run('seen', [item.id]);
  }, [item?.id]); // eslint-disable-line

  if (!item || !host) return null;
  const button = (label: string, icon: ReactNode, onClick: () => void) => (
    <button type="button" className="viewer-button" aria-label={label} title={label} onClick={onClick}>{icon}</button>
  );

  return createPortal(
    <>
      {boxes && item.type === 'photo' && <Boxes item={item} viewer={viewer} onName={faces && !trash ? tag => setNaming({ item, tag }) : undefined} />}
      {naming && <NameDialog {...naming} notify={notify} onClose={() => setNaming(null)} />}
      <div className="viewer-bar top-0 justify-between bg-gradient-to-b pt-[env(safe-area-inset-top)]">
        {button('Schließen', <ChevronLeft size={28} />, () => viewer.current?.close())}
        <p className="text-center text-sm">
          {takenAt(item).toLocaleString('de-DE', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })}
          <span className="block text-xs text-white/60 tabular-nums">
            {Math.min(index, list.length - 1) + 1} von {list.length}
            <span className="hidden sm:inline"> · {item.filename}{item.file_size ? ` · ${bytes(item.file_size)}` : ''}</span>
          </span>
        </p>
        {item.type === 'photo' && item.tags.some(t => t.box)
          ? button(boxes ? 'Markierung ausblenden' : 'Markierung einblenden', <ScanSearch className={boxes ? 'text-accent' : ''} />, () => setBoxes(!boxes))
          : <span className="size-12" />}
      </div>
      <div className="viewer-bar bottom-0 justify-center gap-8 bg-gradient-to-t pb-[env(safe-area-inset-bottom)]">
        {trash
          ? button('Wiederherstellen', <RotateCcw />, () => run('restore', [item.id]))
          : <>
              {button(item.is_favorite ? 'Aus Favoriten entfernen' : 'Zu Favoriten', <Heart className={item.is_favorite ? 'fill-danger text-danger' : ''} />, () => run(item.is_favorite ? 'unfavorite' : 'favorite', [item.id]))}
              <a className="viewer-button" href={`/media/${item.filename}`} download aria-label="Original herunterladen" title="Original herunterladen"><Download /></a>
              {button('In den Papierkorb', <Trash2 />, () => run('trash', [item.id]))}
            </>}
      </div>
    </>, host);
}
