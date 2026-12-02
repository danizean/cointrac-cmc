type HitStore = Map<string, number[]>;

export function allowWindow(
  store: HitStore,
  key: string,
  now: number,
  limit: number,
  windowMs: number,
): boolean {
  const recent = (store.get(key) ?? []).filter((ts) => now - ts < windowMs);
  if (recent.length >= limit) {
    store.set(key, recent);
    return false;
  }
  recent.push(now);
  store.set(key, recent);
  if (store.size > 4000) {
    const oldest = store.keys().next().value;
    if (oldest !== undefined) store.delete(oldest);
  }
  return true;
}

const demoSignIns: HitStore = new Map();
const DEMO_WINDOW_MS = 10 * 60 * 1000;
const DEMO_LIMIT = 8;

export function allowDemoSignIn(key: string, now = Date.now()): boolean {
  return allowWindow(demoSignIns, key, now, DEMO_LIMIT, DEMO_WINDOW_MS);
}
