// The console in other tabs, which shows the levels too: a tab's icon is seen while the tab is not, and
// a tab that nobody sees asks for nothing. So the one that hears of a change of the levels tells them.
import { onUnmounted, watch } from 'vue'
import { start } from './levels'

/** Tell the other tabs when the levels are not what they were, and `ask` when one of them says so. */
export function useOtherTabs(ask: () => Promise<void>): void {
  const tabs = new BroadcastChannel('toft: the levels') // it hears the others, and not itself
  let told = false // by another: the others know it too
  tabs.onmessage = async () => {
    told = true
    await ask()
    told = false
  }
  const levels = () => JSON.stringify(start.value?.levels)
  watch(levels, (_now, before) => { if (before && !told) tabs.postMessage(null) }, { flush: 'sync' })
  onUnmounted(() => tabs.close())
}
