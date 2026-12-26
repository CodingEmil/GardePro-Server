import { ChevronLeft, Download, Heart, RotateCcw, ScanSearch, Trash2 } from 'lucide-react';
import PhotoSwipe from 'photoswipe';
import 'photoswipe/style.css';
import { useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { bytes, takenAt, type Action, type MediaItem } from './api';

/** Follows the picture on screen, including zoom and swipe. */
function Boxes({ item, viewer }: { item: MediaItem; viewer: RefObject<PhotoSwipe | null> }) {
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
      {rect.w > 0 && item.tags.map(({ label, confidence, box }, n) => box && (
        <div key={n} className="absolute rounded-md border-2 border-accent/90"
          style={{ left: rect.x + box[0] * rect.w, top: rect.y + box[1] * rect.h, width: (box[2] - box[0]) * rect.w, height: (box[3] - box[1]) * rect.h }}>
          <span className={`absolute left-0 rounded-md bg-accent px-1.5 py-0.5 text-xs font-medium whitespace-nowrap text-bg ${box[1] > 0.06 ? 'bottom-full mb-1' : 'top-1 ml-1'}`}>
            {label}{confidence != null && ` ${Math.round(confidence * 100)} %`}
          </span>
        </div>
      ))}
    </div>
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

export default function Viewer({ items, ids, start, trash, run, onClose }: {
  items: MediaItem[]; ids: number[]; start: number; trash: boolean; run: (a: Action, ids: number[]) => void; onClose: () => void;
}) {
  const [boxes, setBoxes] = useState(true);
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
      {boxes && item.type === 'photo' && <Boxes item={item} viewer={viewer} />}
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
