import { Download, Heart, RotateCcw, ScanSearch, Trash2 } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import Lightbox from 'yet-another-react-lightbox';
import Video from 'yet-another-react-lightbox/plugins/video';
import Zoom from 'yet-another-react-lightbox/plugins/zoom';
import 'yet-another-react-lightbox/styles.css';
import { bytes, takenAt, type Action, type MediaItem } from './api';

/** Follows the picture on screen, including zoom and swipe. */
function Boxes({ item }: { item: MediaItem }) {
  const [rect, setRect] = useState({ x: 0, y: 0, w: 0, h: 0 });
  useEffect(() => {
    let frame = 0;
    const follow = () => {
      const img = document.querySelector<HTMLImageElement>('.yarl__slide_current .yarl__slide_image');
      if (img?.naturalWidth) {
        const r = img.getBoundingClientRect();
        const scale = Math.min(r.width / img.naturalWidth, r.height / img.naturalHeight);
        const w = img.naturalWidth * scale, h = img.naturalHeight * scale;
        const x = r.left + (r.width - w) / 2, y = r.top + (r.height - h) / 2;
        setRect(old => old.x === x && old.y === y && old.w === w && old.h === h ? old : { x, y, w, h });
      }
      frame = requestAnimationFrame(follow);
    };
    follow();
    return () => cancelAnimationFrame(frame);
  }, []);
  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden">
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

export default function Viewer({ items, ids, start, trash, run, onClose }: {
  items: MediaItem[]; ids: number[]; start: number; trash: boolean; run: (a: Action, ids: number[]) => void; onClose: () => void;
}) {
  const [currentId, setCurrentId] = useState(start);
  const [boxes, setBoxes] = useState(true);

  // Opened list stays fixed, otherwise "Neu" would shrink while you page through it
  const list = useMemo(() => {
    const byId = new Map(items.map(i => [i.id, i]));
    return ids.flatMap(id => byId.get(id) ?? []);
  }, [items, ids]);
  const [index, setIndex] = useState(() => list.findIndex(i => i.id === start));
  const item = list[Math.min(index, list.length - 1)];

  const slides = useMemo(() => list.map(i => i.type === 'photo'
    // The browser takes the small preview and switches to the original once zoomed in.
    // shortcut: assumes 16:9 photos with 8K width, store real sizes if a camera with another format is added
    ? { src: `/preview/${i.id}`, srcSet: [{ src: `/preview/${i.id}`, width: 1600, height: 900 }, { src: `/media/${i.filename}`, width: 7680, height: 4320 }] }
    : { type: 'video' as const, poster: `/preview/${i.id}`, sources: [{ src: `/media/${i.filename}`, type: 'video/mp4' }] },
  ), [list]);

  useEffect(() => { if (!item) onClose(); }, [item, onClose]);
  useEffect(() => { if (item) setCurrentId(item.id); }, [item]);
  useEffect(() => {
    if (item?.id === currentId && item.is_new && !trash) run('seen', [item.id]);
  }, [currentId]); // eslint-disable-line

  if (!item) return null;
  const button = (label: string, icon: React.ReactNode, onClick: () => void) => (
    <button key={label} type="button" className="yarl__button" aria-label={label} title={label} onClick={onClick}>{icon}</button>
  );

  return (
    <Lightbox open close={onClose} index={Math.min(index, list.length - 1)} slides={slides}
      plugins={[Video, Zoom]} carousel={{ finite: true, preload: 1 }} animation={{ swipe: 250 }}
      zoom={{ maxZoomPixelRatio: 1.5, scrollToZoom: true }} video={{ autoPlay: true, muted: true, playsInline: true }}
      on={{ view: v => setIndex(v.index) }}
      labels={{ Previous: 'Zurück', Next: 'Weiter', Close: 'Schließen', 'Zoom in': 'Vergrößern', 'Zoom out': 'Verkleinern' }}
      toolbar={{
        buttons: trash
          ? [button('Wiederherstellen', <RotateCcw />, () => run('restore', [item.id])), 'close']
          : [
              ...(item.tags.some(t => t.box) ? [button(boxes ? 'Markierung ausblenden' : 'Markierung einblenden', <ScanSearch className={boxes ? 'text-accent' : ''} />, () => setBoxes(!boxes))] : []),
              button(item.is_favorite ? 'Aus Favoriten entfernen' : 'Zu Favoriten', <Heart className={item.is_favorite ? 'fill-danger text-danger' : ''} />, () => run(item.is_favorite ? 'unfavorite' : 'favorite', [item.id])),
              <a key="download" className="yarl__button" style={{ display: 'flex' }} href={`/media/${item.filename}`} download aria-label="Original herunterladen" title="Original herunterladen"><Download /></a>,
              button('In den Papierkorb', <Trash2 />, () => run('trash', [item.id])),
              'close',
            ],
      }}
      render={{
        controls: () => (
          <>
            {boxes && item.type === 'photo' && <Boxes item={item} />}
            <p className="pointer-events-none absolute top-0 left-0 p-4 text-sm text-white [text-shadow:0_1px_4px_black]">
              {takenAt(item).toLocaleString('de-DE', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })}
              <span className="ml-3 hidden text-white/60 sm:inline">{item.filename}{item.file_size ? ` · ${bytes(item.file_size)}` : ''}</span>
            </p>
          </>
        ),
      }}
    />
  );
}
