// What a page is about, for what is captured over it: "About: this run" (`screens/inbox/`). The page with
// the focus says it, of two side by side.
import { getCurrentInstance, onBeforeUnmount } from 'vue'

export interface About {
  /** What a link names: `run:ID`, or the id of an artifact. */
  id: string
  /** What it is, in a word: `run`. */
  what: string
  name: string
}
interface Says { about: () => About | null; at: () => unknown }
const pages = new Set<Says>()

/** This component's page is about that, for as long as the component is on it. */
export function useAbout(about: () => About | null): void {
  const me = getCurrentInstance()
  const one: Says = { about, at: () => me?.proxy?.$el }
  pages.add(one)
  onBeforeUnmount(() => pages.delete(one))
}
/** What the page in `pane` is about; null when it is about no one thing. */
export function aboutIn(pane: Element | null | undefined): About | null {
  for (const { about, at } of pages) {
    const its = at()
    if (its instanceof Node && pane?.contains(its)) return about()
  }
  return null
}
