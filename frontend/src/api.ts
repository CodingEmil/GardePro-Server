import { useCallback, useEffect, useState } from 'react';

export interface Tag { label: string; confidence?: number; box?: [number, number, number, number]; by?: 'user' | 'face' | 'series' }

export interface MediaItem {
  id: number;
  filename: string;
  type: 'photo' | 'video';
  file_size: number | null;
  taken_at: string;
  is_new: boolean;
  is_favorite: boolean;
  tags: Tag[];
}

export interface Status {
  revision: number;
  sync: {
    phase: 'idle' | 'connecting' | 'bluetooth' | 'wifi' | 'scanning' | 'downloading';
    done: number;
    total: number;
    running: boolean;
    last_success: string | null;
    last_error: string | null;
    interval: number;
  };
  counts: { total: number; new: number; trash: number; unanalyzed: number };
  ai: boolean;
  faces: boolean;
  disk: { total: number; free: number };
}

export type Action = 'seen' | 'favorite' | 'unfavorite' | 'trash' | 'restore' | 'purge';

/** Resolves with the answer or throws an Error whose message can be shown to the user. */
export async function call<T = void>(path: string, body?: unknown, method = 'POST'): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error('Der Server ist nicht erreichbar');
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(typeof data?.detail === 'string' ? data.detail : res.status === 422 ? 'Ungültige Eingabe' : `Fehler ${res.status}`);
  }
  return data as T;
}

export const get = <T,>(path: string) => call<T>(path, undefined, 'GET');

export function useStatus() {
  const [status, setStatus] = useState<Status | null>(null);
  const [online, setOnline] = useState(true);
  useEffect(() => {
    const events = new EventSource('/api/events');
    events.onmessage = e => { setStatus(JSON.parse(e.data)); setOnline(true); };
    events.onerror = () => setOnline(false);
    return () => events.close();
  }, []);
  return { status, online };
}

const patches: Partial<Record<Action, Partial<MediaItem>>> = {
  seen: { is_new: false }, favorite: { is_favorite: true }, unfavorite: { is_favorite: false },
};

export function useMedia(trash: boolean, revision: number | undefined) {
  const [items, setItems] = useState<MediaItem[] | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let current = true;
    get<MediaItem[]>(`/api/media?trash=${trash}`)
      .then(data => { if (current) { setItems(data); setError(''); } })
      .catch(e => { if (current) setError(e.message); });
    return () => { current = false; };
  }, [trash, revision]);

  /** Shows the result at once; the next revision brings the server's view. */
  const act = useCallback(async (action: Action, ids: number[]) => {
    const hit = new Set(ids);
    const patch = patches[action];
    setItems(old => old && (patch
      ? old.map(i => hit.has(i.id) ? { ...i, ...patch } : i)
      : old.filter(i => !hit.has(i.id))));
    try {
      await call('/api/media', { action, ids });
    } catch (e) {
      setItems(await get<MediaItem[]>(`/api/media?trash=${trash}`).catch(() => null));
      throw e;
    }
  }, [trash]);

  return { items, error, act };
}

export interface Person { name: string; photos: number; faces: number }

export const isPerson = (tag: Tag) => tag.label === 'Mensch' || !!tag.by;

export const takenAt = (item: MediaItem) => new Date(item.taken_at.replace(' ', 'T'));

export const labels = (item: MediaItem) => [...new Set(item.tags.map(t => t.label))];

export function bytes(n: number) {
  const unit = n < 1e6 ? 'KB' : n < 1e9 ? 'MB' : 'GB';
  const value = n / { KB: 1e3, MB: 1e6, GB: 1e9 }[unit];
  return `${value.toLocaleString('de-DE', { maximumFractionDigits: 1 })} ${unit}`;
}

export function ago(iso: string) {
  const minutes = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
  const f = new Intl.RelativeTimeFormat('de', { numeric: 'auto' });
  if (minutes > -60) return f.format(Math.min(0, minutes), 'minute');
  if (minutes > -1440) return f.format(Math.round(minutes / 60), 'hour');
  return f.format(Math.round(minutes / 1440), 'day');
}
