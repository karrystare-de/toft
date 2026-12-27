// Ctrl+F on a page that has a text: into the text and its own find, wherever on the page the focus is. The
// browser's would find only what is drawn of a long text. Of two texts side by side it is the one of the side
// with the focus; while neither has it, as after a press in the menu, the one that had it last. The page
// itself binds the act `find` to it.
import { onBeforeUnmount, onMounted } from 'vue'
import type { Editor } from './editor/editor'
import { isTextAwaited, meant, toText } from './letters'

interface Text { box: () => HTMLElement | null | undefined; open: () => void }
let last: Text | null = null // that had the focus
const isOnAPage = () => !!document.activeElement?.closest('main, .beside-page')

/** The find of the text in `box`, for which `editor` gives null while it still loads. */
export function useTextFind(box: Text['box'], editor: () => Editor | null) {
  const mine: Text = {
    box,
    open() {
      const its = editor()
      if (!its) return void toText('find')
      meant()
      its.find()
    },
  }
  const had = () => { last = mine }
  onMounted(() => box()?.addEventListener('focusin', had))
  onBeforeUnmount(() => { if (last === mine) last = null })
  return {
    find: () => { (!isOnAPage() && last?.box()?.isConnected ? last : mine).open() },
    /** To be called once the text is there: whether its reader waits for its find, which is open now. */
    findIfAsked(): boolean {
      if (!isTextAwaited('find')) return false
      mine.open()
      return true
    },
  }
}
