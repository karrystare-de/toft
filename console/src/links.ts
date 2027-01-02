// A link that goes its own way: to where a level was left, say, which its address can't name.

/** What a click on a link does: `go`, in place of its address. One that asks the browser for a tab or a window
 * of its own, as with Ctrl or the middle button, is the browser's, and leads to that address. */
export const byClick = (go: () => void) => (event: MouseEvent): void => {
  if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  go()
}
