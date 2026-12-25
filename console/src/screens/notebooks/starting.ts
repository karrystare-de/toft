// The JupyterLabs that this page is starting: once each, also when two pages side by side show the
// level, or one is left and opened again meanwhile.
import { shallowReactive } from 'vue'
import { make } from '../search/started'

const starts = shallowReactive(new Map<string, Promise<unknown>>())
export const opening = {
  has: (level: string): boolean => starts.has(level),
  start(level: string): Promise<unknown> {
    const before = starts.get(level)
    if (before) return before
    const mine = make(level, 'notebook.start', {}).finally(() => { starts.delete(level) })
    starts.set(level, mine)
    return mine
  },
}
