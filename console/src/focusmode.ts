// Focus mode: a text alone on the window, for who writes or reads it. The menu, the header, the tabs, the
// properties and the side panels go; its title stays, and what its reader must know: whether it is saved, a
// failure, a question about two texts, a notice with its Undo. It is of the window, so of both of two pages
// side by side; it stays from one text to the next, ends with the last one, and is kept nowhere.
import { computed, nextTick, onBeforeUnmount, ref, shallowReactive, watch } from 'vue'
import { followLost } from './focus'
import { isTyping, useKey } from './keys'
import { fold, folded } from './menu'

const isOn = ref(false)
const texts = shallowReactive(new Set<symbol>()) // the pages that are open with a text, or ask for theirs
export const focusing = computed(() => isOn.value && texts.size > 0)
watch(focusing, (is) => { document.documentElement.classList.toggle('is-focused', is) }, { flush: 'sync' })
// its key works here too: who asks for the menu gets it, and is not left with one that folds unseen
watch(folded, () => {
  if (!focusing.value) return
  isOn.value = false
  fold(false)
})

/** For a page of a text, from its beginning on: `has` says whether there is one, or may be. */
export function useText(has: () => boolean): void {
  const me = Symbol('a text')
  const goes = () => {
    texts.delete(me)
    void nextTick(() => { if (!texts.size) isOn.value = false }) // the next page may have a text too
  }
  watch(has, (is) => { if (is) texts.add(me); else goes() }, { immediate: true, flush: 'sync' })
  onBeforeUnmount(goes)
}
/** What turns focus mode on and off, for the button that does. `around` makes the change, and the text stays
 * at the line it was at; `toText` has the focus when what had it goes. */
export function useFocusMode(around: (change: () => Promise<void>) => Promise<void>, toText: () => void): () => Promise<void> {
  const turn = () => around(async () => {
    isOn.value = !isOn.value
    await nextTick()
  })
  // Esc in a text, or in a field, is that one's own
  useKey(() => 'cancel', () => void turn(), { does: () => 'Leave focus mode', enabled: () => focusing.value && !isTyping(), spare: true, aside: true })
  followLost(focusing, () => ({ focus: toText }))
  return turn
}
