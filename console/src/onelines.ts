// What is pasted with line breaks into a field of one line. One rule for every such field: its lines go in
// as one, with a space where a break was, and the page says so. A browser says nothing, and leaves
// the blanks that a line began with. In a list with commas (`data-between=", "`) a break is a comma.
//
// A field whose text may have lines takes the paste itself, and keeps them: a param of a call
// (`FormField`), a secret (`HiddenInput`). A text of several lines, as quick capture's, is no such field.
import { onBeforeUnmount, onMounted } from 'vue'
import { NAMES_NOTHING, tell } from './notices'

const ONE_LINE = 'input:not([type]), input[type=text], input[type=search]'

function pasted(event: ClipboardEvent): void {
  const [field] = event.composedPath()
  if (event.defaultPrevented || !(field instanceof HTMLInputElement) || !field.matches(ONE_LINE) || field.readOnly) return
  const lines = (event.clipboardData?.getData('text/plain') ?? '').split(/[\r\n]+/).map((line) => line.trim()).filter(Boolean)
  if (lines.length < 2) return
  event.preventDefault()
  const { between = ' ' } = field.dataset
  // as if it was typed: the field takes no more than it may, and its own Ctrl+Z takes it back
  document.execCommand('insertText', false, lines.map((line, at) => (at < lines.length - 1 && line.endsWith(between.trim()) ? line.slice(0, line.length - between.trim().length) : line)).join(between))
  tell(`${lines.length} lines were pasted as one${between === ' ' ? ': this field takes one line.' : ', with commas between them.'}`, { on: NAMES_NOTHING })
}

/** Keep to that rule in every field of the page, for as long as it is open. */
export function useOneLines(): void {
  onMounted(() => window.addEventListener('paste', pasted))
  onBeforeUnmount(() => window.removeEventListener('paste', pasted))
}
