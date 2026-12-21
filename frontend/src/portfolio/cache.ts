import { request } from '../lib/api/client'

const TTL = 15 * 60 * 1000
const store = new Map<string, { at: number; value: Promise<unknown> }>()

/** GET once and reuse the answer for 15 minutes, so switching tabs or stocks does not fetch it again. Errors are not kept. */
export function cached<T>(url: string): Promise<T> {
  const hit = store.get(url)
  if (hit && Date.now() - hit.at < TTL) return hit.value as Promise<T>
  const value = request<T>(url)
  store.set(url, { at: Date.now(), value })
  value.catch(() => store.delete(url))
  return value
}

export const clearCache = () => store.clear()
