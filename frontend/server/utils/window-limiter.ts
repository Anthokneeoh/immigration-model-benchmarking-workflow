export interface WindowEntry {
  count: number
  expiresAt: number
}

export function takeWindowSlot(
  entries: Map<string, WindowEntry>,
  key: string,
  limit: number,
  windowMs: number,
  now: number,
): boolean {
  const current = entries.get(key)
  if (!current || current.expiresAt <= now) {
    entries.set(key, { count: 1, expiresAt: now + windowMs })
    return true
  }
  if (current.count >= limit) return false
  current.count += 1
  return true
}

export function removeExpiredWindows(entries: Map<string, WindowEntry>, now: number) {
  for (const [key, value] of entries) {
    if (value.expiresAt <= now) entries.delete(key)
  }
}
