// Ctrl+F on a page that has a text: into the text and its own find, wherever on the page the focus is. The
// browser's would find only what is drawn of a long text. Of two texts side by side it is the one of the side
// with the focus; while neither has it, as after a press in the menu, the one that had it last.
import { onBeforeUnmount, onMounted } from 'vue'
import type { Editor } from './editor/editor'
import { useKey } from './keys'
import { isTextAwaited, meant, toText } from './letters'

interface Text { box: () => HTMLElement | null | undefined; find: () => void }
let last: Text | null = null // that had the focus
const isOnAPage = () => !!document.activeElement?.closest('main, .beside-page')

/** The find of the text in `box`. `editor` gives null while that is still loading, and `isLost` says that it
 * never comes: the key is the browser's then. What this gives is to be called once the text is there: whether
 * its reader waits for its find, which is open now. */
export function useTextFind(box: Text['box'], editor: () => Editor | null, isLost: () => boolean): () => boolean {
  const mine: Text = {
    box,
    find() {
      const its = editor()
      if (!its) return void toText('find')
      meant()
      its.find()
    },
  }
  const had = () => { last = mine }
  onMounted(() => box()?.addEventListener('focusin', had))
  onBeforeUnmount(() => { if (last === mine) last = null })
  useKey(() => 'find', () => (!isOnAPage() && last?.box()?.isConnected ? last : mine).find(), { does: () => 'Find in the text', enabled: () => !isLost() })
  return () => {
    if (!isTextAwaited('find')) return false
    mine.find()
    return true
  }
}
