import { useEffect, useState } from 'react';
import { call, get } from './api';
import { ActionButton } from './ui';

type Info = Record<string, string | number | undefined>;

const NAMES: Record<string, string> = { auto_mode: 'Auto', day_mode: 'Tag', night_mode: 'Nacht', normal: 'An', off: 'Aus' };

function Choice({ label, options, value, onChange }: {
  label: string; options: [number, string][]; value: number | null; onChange: (v: number) => void;
}) {
  return (
    <fieldset className="mb-5">
      <legend className="mb-2 text-sm text-muted">{label}</legend>
      <div className="flex gap-2">
        {options.map(([v, text]) => (
          <button key={v} type="button" aria-pressed={value === v} onClick={() => onChange(v)}
            className={`btn flex-1 px-2 ${value === v ? 'btn-primary' : ''}`}>{text}</button>
        ))}
      </div>
    </fieldset>
  );
}

export default function CameraPage() {
  const [info, setInfo] = useState<Info | null>(null);
  const [mode, setMode] = useState<number | null>(null);
  const [quality, setQuality] = useState<number | null>(null);

  // Refreshing also keeps the connection open; without it the server lets the camera sleep after two minutes
  useEffect(() => {
    get<Info>('/api/camera').then(setInfo).catch(() => {});
    return () => { call('/api/camera/disconnect').catch(() => {}); };
  }, []);
  const connected = info !== null;
  useEffect(() => {
    if (!connected) return;
    const id = setInterval(() => {
      if (!document.hidden) get<Info>('/api/camera').then(setInfo).catch(() => setInfo(null));
    }, 30_000);
    return () => clearInterval(id);
  }, [connected]);

  if (!info) {
    return (
      <div className="card mx-auto mt-10 max-w-md text-center">
        <h1 className="text-xl font-semibold">Kamera verbinden</h1>
        <p className="mt-2 mb-6 text-sm text-muted">
          Weckt die Kamera per Bluetooth und verbindet sich mit ihrem WLAN. Das dauert bis zu einer Minute.
          Die Verbindung wird getrennt, sobald du diese Seite verlässt.
        </p>
        <ActionButton className="btn btn-primary w-full" run={async () => setInfo(await call<Info>('/api/camera/connect'))}>Verbinden</ActionButton>
      </div>
    );
  }

  const battery = typeof info.voltage === 'number' ? info.voltage : null;
  const facts: [string, unknown][] = [
    ['Temperatur', info.temperature != null && `${info.temperature} °C`],
    ['Spannung', info.vol_value != null && `${info.vol_value} mV`],
    ['Externe Versorgung', info.ext_power != null && (info.ext_power ? 'Ja' : 'Nein')],
    ['Solar', typeof info.solar_voltage === 'number' && (info.solar_voltage >= 0 ? `${info.solar_voltage} mV` : 'Nicht angeschlossen')],
    ['Kamera-Uhr', info.clock],
    ['Zeitzone', info.tz],
    ['Infrarot', info.irStatus && (NAMES[info.irStatus] ?? info.irStatus)],
    ['Infrarot-Leistung', info.irPower],
    ['Tag/Nacht', info.DayNightMode && (NAMES[info.DayNightMode] ?? info.DayNightMode)],
    ['Firmware', info.ver],
  ];

  return (
    <div className="mx-auto grid max-w-4xl gap-4 pt-6 md:grid-cols-2">
      <section className="card">
        <div className="flex items-start justify-between">
          <h1 className="text-xl font-semibold">{info.product || info.model || 'Kamera'}</h1>
          <button className="text-sm text-muted hover:text-text" onClick={() => { call('/api/camera/disconnect').catch(() => {}); setInfo(null); }}>Trennen</button>
        </div>
        {battery !== null && (
          <div className="mt-4">
            <div className="flex justify-between text-sm"><span className="text-muted">Akku</span><span className="font-semibold tabular-nums">{battery} %</span></div>
            <div className="mt-2 h-2 overflow-hidden rounded-full bg-line">
              <div className={`h-full ${battery > 50 ? 'bg-accent' : battery > 20 ? 'bg-warn' : 'bg-danger'}`} style={{ width: `${Math.min(100, battery)}%` }} />
            </div>
          </div>
        )}
        <dl className="mt-5 space-y-2.5 text-sm">
          {facts.filter(([, v]) => v !== false && v != null && v !== '').map(([k, v]) => (
            <div key={k} className="flex justify-between gap-4"><dt className="text-muted">{k}</dt><dd className="text-right">{String(v)}</dd></div>
          ))}
        </dl>
      </section>

      <section className="card h-fit">
        <h2 className="mb-1 text-lg font-semibold">Aufnahme</h2>
        <p className="mb-5 text-sm text-muted">Die Kamera verrät ihre aktuelle Einstellung nicht. Geändert wird nur, was du auswählst.</p>
        <Choice label="Modus" options={[[0, 'Foto'], [1, 'Video'], [2, 'Beides']]} value={mode} onChange={setMode} />
        <Choice label="Foto-Qualität" options={[[25, 'Standard'], [27, 'Hoch']]} value={quality} onChange={setQuality} />
        <ActionButton className="btn btn-primary w-full" done="Übernommen" disabled={mode === null && quality === null}
          run={() => call('/api/camera/settings', { photo_or_video: mode, photo_quality: quality })}>Übernehmen</ActionButton>
      </section>
    </div>
  );
}
