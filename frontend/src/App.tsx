import { Camera, Images, RefreshCw, Settings, Trash2, Users } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { ago, call, useStatus, type Status } from './api';
import CameraPage from './CameraPage';
import Gallery from './Gallery';
import PeoplePage from './PeoplePage';
import SettingsPage from './SettingsPage';
import { Toast, type Notice } from './ui';

const PAGES = [
  { id: 'galerie', label: 'Galerie', icon: Images },
  { id: 'personen', label: 'Personen', icon: Users },
  { id: 'kamera', label: 'Kamera', icon: Camera },
  { id: 'papierkorb', label: 'Papierkorb', icon: Trash2 },
  { id: 'einstellungen', label: 'Einstellungen', icon: Settings },
];

const PHASES = {
  idle: '', connecting: 'Suche Kamera…', bluetooth: 'Wecke Kamera…', wifi: 'Verbinde WLAN…', scanning: 'Suche neue Bilder…',
};

function syncText({ sync }: Status) {
  if (sync.phase === 'downloading') return `Lade ${sync.done} / ${sync.total}`;
  if (sync.running) return PHASES[sync.phase];
  return sync.last_success ? `Zuletzt ${ago(sync.last_success)}` : 'Noch nie synchronisiert';
}

/** What the Pi is doing right now, in one line. */
function Activity({ status }: { status: Status }) {
  const { sync, counts, ai } = status;
  const looking = ai && counts.unanalyzed > 0;
  const text = sync.running
    ? sync.phase === 'downloading' ? `Lädt Aufnahmen von der Kamera: ${sync.done} von ${sync.total}` : PHASES[sync.phase]
    : looking ? `KI sieht sich die Aufnahmen an, noch ${counts.unanalyzed.toLocaleString('de-DE')} von ${counts.total.toLocaleString('de-DE')}`
    : 'Alles fertig, wartet auf neue Aufnahmen';
  const busy = sync.running || looking;
  return (
    <p className="mt-4 flex items-center gap-2.5 text-sm text-muted tabular-nums">
      <span className={`size-2 shrink-0 rounded-full bg-accent ${busy ? 'animate-pulse' : 'opacity-40'}`} />
      {text}
    </p>
  );
}

function usePage() {
  const read = () => PAGES.find(p => p.id === location.hash.slice(1))?.id ?? 'galerie';
  const [page, setPage] = useState(read);
  useEffect(() => {
    const change = () => { setPage(read()); scrollTo(0, 0); };
    addEventListener('hashchange', change);
    return () => removeEventListener('hashchange', change);
  }, []);
  return page;
}

export default function App() {
  const page = usePage();
  const { status, online } = useStatus();
  const [notice, setNotice] = useState<Notice | null>(null);
  const clear = useCallback(() => setNotice(null), []);
  const running = status?.sync.running ?? false;

  const nav = (mobile: boolean) => PAGES.map(({ id, label, icon: Icon }) => (
    <a key={id} href={`#${id}`} aria-current={page === id ? 'page' : undefined} aria-label={label}
      className={`flex items-center gap-2 rounded-xl transition-colors ${page === id ? 'text-accent' : 'text-muted hover:text-text'} ${
        mobile ? 'flex-1 flex-col gap-1 py-2 text-[11px]' : `px-3 py-2 text-sm font-medium ${page === id ? 'bg-raised' : ''}`}`}>
      <Icon size={mobile ? 22 : 18} />
      <span className={mobile ? '' : 'hidden lg:inline'}>{label}</span>
    </a>
  ));

  return (
    <div className="min-h-dvh pb-24 sm:pb-8">
      <header className="sticky top-0 z-30 border-b border-line bg-bg/90 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-[1800px] items-center gap-6 px-4 sm:px-6">
          <a href="#galerie" className="text-lg font-bold tracking-tight">Garde<span className="text-accent">Pro</span></a>
          <nav className="hidden gap-1 sm:flex">{nav(false)}</nav>
          <div className="ml-auto flex items-center gap-3">
            <span className="text-xs text-muted tabular-nums">
              {!online ? <span className="text-warn">Verbinde neu…</span> : status && syncText(status)}
            </span>
            <button className="btn px-3" disabled={running} aria-label="Jetzt synchronisieren" title="Jetzt synchronisieren"
              onClick={() => call('/api/sync').catch(e => setNotice({ text: e.message, bad: true }))}>
              <RefreshCw size={18} className={running ? 'animate-spin' : ''} />
            </button>
          </div>
        </div>
        {running && status!.sync.total > 0 && (
          <div className="h-0.5 bg-accent transition-[width]" style={{ width: `${100 * status!.sync.done / status!.sync.total}%` }} />
        )}
      </header>

      <main className="mx-auto max-w-[1800px] px-4 sm:px-6">
        {status?.sync.last_error && !running && (
          <p className="mt-4 rounded-xl border border-warn/30 bg-warn/10 px-4 py-3 text-sm text-warn">
            Letzter Sync: {status.sync.last_error}
          </p>
        )}
        {page === 'galerie' && status && online && <Activity status={status} />}
        {(page === 'galerie' || page === 'papierkorb') && (
          <Gallery key={page} trash={page === 'papierkorb'} status={status} notify={setNotice} />
        )}
        {page === 'personen' && (status?.faces === false
          ? <p className="py-24 text-center text-muted">Die Modelle für Gesichter fehlen auf dem Pi.</p>
          : <PeoplePage notify={setNotice} />)}
        {page === 'kamera' && <CameraPage />}
        {page === 'einstellungen' && <SettingsPage status={status} />}
      </main>

      <nav className="fixed inset-x-0 bottom-0 z-30 flex border-t border-line bg-bg/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md sm:hidden">
        {nav(true)}
      </nav>
      {notice && <Toast notice={notice} onDone={clear} />}
    </div>
  );
}
