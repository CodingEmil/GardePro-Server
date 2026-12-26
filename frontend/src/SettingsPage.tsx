import { useEffect, useState, type ReactNode } from 'react';
import { bytes, call, get, type Person, type Status } from './api';
import { ActionButton, Confirm } from './ui';

interface Form {
  camera_ip: string; camera_port: number;
  sync_interval_minutes: number; auto_sync_enabled: boolean;
  bt_mac_address: string; bt_adapter: string;
  wifi_ssid: string; wifi_password?: string; wifi_adapter: string;
  wifi_password_saved: boolean;
  site_url: string;
  wifi_adapters: { device: string; connection: string }[];
  bt_adapters: string[];
}

const NTFY = `${location.hostname}:8090`; // see docker-compose.yml

const INTERVALS = [[0, 'Nur manuell'], [15, 'Alle 15 Minuten'], [30, 'Alle 30 Minuten'], [60, 'Jede Stunde'], [120, 'Alle 2 Stunden'], [360, 'Alle 6 Stunden'], [1440, 'Einmal am Tag']] as const;

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm text-muted">{label}</span>
      {children}
      {hint && <span className="mt-1.5 block text-xs text-muted">{hint}</span>}
    </label>
  );
}

function Logs() {
  const [entries, setEntries] = useState<{ ts: string; level: string; msg: string }[]>([]);
  useEffect(() => {
    const load = () => get<typeof entries>('/api/logs').then(setEntries).catch(() => {});
    load();
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, []);
  return (
    <div className="mt-4 max-h-80 space-y-1 overflow-y-auto rounded-xl bg-bg p-3 font-mono text-xs">
      {entries.toReversed().map((e, n) => (
        <p key={n} className={e.level === 'ERROR' ? 'text-danger' : e.level === 'WARNING' ? 'text-warn' : 'text-text'}>
          <span className="mr-2 text-muted">{e.ts}</span>{e.msg}
        </p>
      ))}
      {!entries.length && <p className="text-muted">Noch keine Einträge</p>}
    </div>
  );
}

function People() {
  const [people, setPeople] = useState<Person[]>([]);
  const [forgetting, setForgetting] = useState('');
  const [error, setError] = useState('');
  const load = () => get<Person[]>('/api/people').then(setPeople).catch(e => setError(e.message));
  useEffect(() => { load(); }, []);
  return (
    <section className="card space-y-4">
      <h2 className="text-lg font-semibold">Personen</h2>
      <p className="text-sm text-muted">Unter <a className="text-accent" href="#personen">Personen</a> gehst du alle Menschen der Reihe nach durch. Zwei bis drei Bilder pro Person mit gut sichtbarem Gesicht helfen. Gesichter bleiben auf dem Pi, gespeichert werden nur die von benannten Personen.</p>
      {people.map(p => (
        <div key={p.name} className="flex items-center justify-between gap-3 text-sm">
          <span className="min-w-0 truncate">{p.name} <span className="text-muted">{p.photos} {p.photos === 1 ? 'Foto' : 'Fotos'}{p.faces ? '' : ', noch kein Gesicht'}</span></span>
          <button type="button" className="btn shrink-0" onClick={() => setForgetting(p.name)}>Vergessen</button>
        </div>
      ))}
      {error && <p role="status" className="text-sm text-danger">{error}</p>}
      {forgetting && (
        <Confirm title={`${forgetting} vergessen?`} action="Vergessen" onClose={() => setForgetting('')}
          text="Der Name und die gespeicherten Gesichter werden gelöscht. Die Fotos bleiben und zeigen wieder „Mensch“."
          onYes={() => call('/api/people/forget', { name: forgetting }).then(load).catch(e => setError(e.message))} />
      )}
    </section>
  );
}

export default function SettingsPage({ status }: { status: Status | null }) {
  const [form, setForm] = useState<Form | null>(null);
  const [error, setError] = useState('');
  const [showLogs, setShowLogs] = useState(false);
  useEffect(() => { get<Form>('/api/settings').then(setForm).catch(e => setError(e.message)); }, []);
  if (!form) return <p className="py-24 text-center text-muted">{error || 'Lade…'}</p>;

  const set = (change: Partial<Form>) => setForm({ ...form, ...change });
  const text = (key: 'camera_ip' | 'bt_mac_address' | 'wifi_ssid' | 'site_url', placeholder = '') => (
    <input className="input" value={form[key]} placeholder={placeholder} onChange={e => set({ [key]: e.target.value })} />
  );
  const adapter = (key: 'wifi_adapter' | 'bt_adapter', options: [string, string][]) => (
    <select className="input" value={form[key]} onChange={e => set({ [key]: e.target.value })}>
      <option value="">Automatisch</option>
      {options.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      {form[key] && !options.some(([v]) => v === form[key]) && <option value={form[key]}>{form[key]} (nicht angeschlossen)</option>}
    </select>
  );
  const interval = form.auto_sync_enabled ? form.sync_interval_minutes : 0;

  return (
    <div className="mx-auto max-w-4xl pt-6">
      <div className="grid items-start gap-4 md:grid-cols-2">
        <section className="card space-y-4">
          <h2 className="text-lg font-semibold">Kamera</h2>
          <Field label="Sync">
            <select className="input" value={interval}
              onChange={e => { const v = Number(e.target.value); set(v ? { sync_interval_minutes: v, auto_sync_enabled: true } : { auto_sync_enabled: false }); }}>
              {INTERVALS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              {!INTERVALS.some(([v]) => v === interval) && <option value={interval}>Alle {interval} Minuten</option>}
            </select>
          </Field>
          <Field label="WLAN-Name der Kamera">{text('wifi_ssid', 'GardePro_…')}</Field>
          <Field label="WLAN-Passwort">
            <input className="input" type="password" autoComplete="new-password" value={form.wifi_password ?? ''} onChange={e => set({ wifi_password: e.target.value })}
              placeholder={form.wifi_password_saved ? 'Gespeichert, leer lassen zum Behalten' : ''} />
          </Field>
          <Field label="WLAN-Adapter" hint="Automatisch nimmt den Adapter, der gerade nicht im Heimnetz hängt, also den Stick.">
            {adapter('wifi_adapter', form.wifi_adapters.map(a => [a.device, a.connection ? `${a.device} (${a.connection})` : `${a.device} (frei)`]))}
          </Field>
          <Field label="Bluetooth-Adresse der Kamera">{text('bt_mac_address', 'AA:BB:CC:DD:EE:FF')}</Field>
          <Field label="Bluetooth-Adapter">{adapter('bt_adapter', form.bt_adapters.map(a => [a, a]))}</Field>
          <div className="grid grid-cols-[1fr_6rem] gap-3">
            <Field label="IP-Adresse">{text('camera_ip')}</Field>
            <Field label="Port"><input className="input" type="number" value={form.camera_port} onChange={e => set({ camera_port: Number(e.target.value) })} /></Field>
          </div>
        </section>

        <div className="space-y-4">
          <section className="card space-y-4">
            <h2 className="text-lg font-semibold">Benachrichtigungen</h2>
            <p className="text-sm text-muted">Installiere die App „ntfy“ und abonniere dort dieses Thema auf deinem eigenen Server. Es läuft alles über den Pi.</p>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm select-text">
              <dt className="text-muted">Server</dt><dd className="break-all">http://{NTFY}</dd>
              <dt className="text-muted">Thema</dt><dd>gardepro</dd>
            </dl>
            <a className="btn" href={`ntfy://${NTFY}/gardepro?secure=false`}>In der App abonnieren (Android)</a>
            <Field label="Adresse dieser Website" hint="Für die Knöpfe „Bild ansehen“ und „Galerie“ in den Meldungen. Nimm die Adresse, unter der das Handy die Website erreicht. Leer = keine Knöpfe.">
              {text('site_url', location.origin)}
            </Field>
            <ActionButton done="Gesendet" run={() => call('/api/ntfy/test')}>Test senden</ActionButton>
          </section>
          {status?.faces && <People />}
          <section className="card space-y-5">
            <h2 className="text-lg font-semibold">System</h2>
            {status && <p className="text-sm text-muted">{bytes(status.disk.free)} von {bytes(status.disk.total)} frei</p>}
            <div>
              <p className="mb-2 text-sm text-muted">Tiererkennung: {!status?.ai ? 'kein Modell vorhanden' : status.counts.unanalyzed ? `noch ${status.counts.unanalyzed} Aufnahmen` : 'alles analysiert'}</p>
              <p className="mb-2 text-xs text-muted">Neu analysieren ersetzt alle Markierungen außer den von dir vergebenen Namen und dauert auf dem Pi lange.</p>
              <ActionButton disabled={!status?.ai} done="Läuft im Hintergrund" run={() => call('/api/ai/rescan')}>Alles neu analysieren</ActionButton>
            </div>
            <div>
              <p className="mb-2 text-sm text-muted">Fehlen Bilder? Der nächste Sync prüft dann jede Datei auf der Kamera.</p>
              <ActionButton done="Beim nächsten Sync wird alles geprüft" run={() => call('/api/sync/reset')}>Vollständig prüfen</ActionButton>
            </div>
            <div>
              <button type="button" className="btn" aria-expanded={showLogs} onClick={() => setShowLogs(!showLogs)}>{showLogs ? 'Protokoll ausblenden' : 'Protokoll anzeigen'}</button>
              {showLogs && <Logs />}
            </div>
          </section>
        </div>
      </div>
      <div className="mt-6">
        <ActionButton className="btn btn-primary w-full sm:w-auto sm:px-10" done="Gespeichert" run={async () => {
          const { wifi_password_saved, wifi_adapters, bt_adapters, ...changes } = form;
          setForm(await call<Form>('/api/settings', changes, 'PUT'));
        }}>Speichern</ActionButton>
      </div>
    </div>
  );
}
