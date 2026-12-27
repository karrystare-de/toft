// The dialogs that are open over the page. A browser lets nothing outside the one on top be
// pressed, read out or given the focus, so what has to be reached all the same is put in it: the
// notice of the last change, with its Undo.
import { computed, shallowReactive, watch } from 'vue'
import { isWayOut } from './keys'

const open = shallowReactive<HTMLDialogElement[]>([])
/** The one on top; undefined while the page can be used. */
export const onTop = computed(() => open.at(-1))

/** Open `box` over the page. */
export function openOver(box: HTMLDialogElement | null): void {
  if (!box) return
  box.showModal()
  open.push(box)
}
/** Close it, or one that was opened in the page (`show`). */
export function closeBox(box: HTMLDialogElement | null): void {
  const at = box ? open.indexOf(box) : -1
  if (at >= 0) open.splice(at, 1)
  // the caret must not go with the box: Edge gives the field below the focus back then, but no caret,
  // and nothing that is typed comes into it
  const selection = getSelection()
  if (selection && box?.contains(selection.anchorNode)) selection.removeAllRanges()
  box?.close()
}

/** Do `then` once the form that opens next is left, and not once something was made in it: what its reader did
 * last tells (`isWayOut`). It may still ask for what it shows, so it is waited for while `isIts` says that the
 * next one is it. */
export function onceLeft(isIts: () => boolean, then: () => void): void {
  let box: HTMLDialogElement | undefined
  const stop = watch(onTop, (now) => {
    if (!box) {
      if (!isIts()) return stop()
      box = now
    } else if (!open.includes(box)) {
      stop()
      if (isWayOut()) then()
    }
  }, { flush: 'sync' }) // before anything else is pressed
}
