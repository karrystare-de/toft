// Tasks move between lists as they change. The focus moves with its task (`data-task`: a card, or
// a row and what is in it), and goes to the one that took its place when its own no longer shows. It
// goes to the box when what had it stood beside the tasks, and is gone.
import { nextTick, onBeforeUpdate, onUpdated } from 'vue'

export function useTaskFocus(box: () => HTMLElement | null | undefined): { focusOn: (id: string) => Promise<void> } {
  const all = () => [...box()?.querySelectorAll<HTMLElement>('[data-task]') ?? []]
  let had: { id: string | undefined; place: number; tag: string } | null = null
  onBeforeUpdate(() => {
    const now = document.activeElement
    if (!now || !box()?.contains(now)) return void (had = null)
    const rows = all()
    const place = rows.findIndex((one) => one.contains(now))
    had = { id: rows[place]?.dataset.task, place, tag: now.tagName }
  })
  onUpdated(() => {
    if (!had || document.activeElement !== document.body) return
    const now = all()
    const { id, place, tag } = had
    const next = now.find((one) => one.dataset.task === id) ?? now[Math.min(place, now.length - 1)]
    ;((next?.tagName === tag ? next : next?.querySelector<HTMLElement>(tag)) ?? box())?.focus()
  })
  /** Put the focus on a task that may show only once the page is as it will be. */
  async function focusOn(id: string): Promise<void> {
    await nextTick()
    all().find((one) => one.dataset.task === id)?.focus()
  }
  return { focusOn }
}
