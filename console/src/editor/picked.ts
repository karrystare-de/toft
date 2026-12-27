// What is picked over several lines is taken out here, and what comes in its place is put in here. A
// browser would do both in the page, for CodeMirror to read back as the text; and lines that are laid out
// as the rows of a table (`look.ts`) it takes apart in its own way: line ends that nobody typed were in the
// text then, and letters that nobody picked were gone.
import { EditorView, ViewPlugin } from '@codemirror/view'

/** What `event` is about to change: a word that is offered in place of another says so itself, as does
 * what is deleted at a cursor; else it is what is picked. */
function rangeOf(view: EditorView, event: InputEvent): { from: number; to: number } {
  const { main } = view.state.selection
  const [its] = main.empty || event.inputType === 'insertReplacementText' ? event.getTargetRanges() : []
  if (!its) return main
  const [start, end] = [view.posAtDOM(its.startContainer, its.startOffset), view.posAtDOM(its.endContainer, its.endOffset)]
  return { from: Math.min(start, end), to: Math.max(start, end) }
}
const textOf = ({ data, dataTransfer, inputType }: InputEvent): string =>
  (/^insert(?:Paragraph|LineBreak)$/.test(inputType) ? '\n' : inputType.startsWith('insert') ? data ?? dataTransfer?.getData('text/plain') ?? '' : '')

const letters = EditorView.domEventHandlers({
  beforeinput(event, view) {
    if (!event.cancelable || event.inputType.startsWith('history')) return false // its Undo is the editor's own
    const { state } = view
    const { from, to } = rangeOf(view, event)
    const text = textOf(event)
    if (state.doc.lineAt(from).to >= to && !/[\r\n]/.test(text)) return false
    if (state.readOnly || event.inputType.startsWith('format')) return true // there is nothing to underline in a text of letters
    const insert = state.toText(text)
    view.dispatch({ changes: { from, to, insert }, selection: { anchor: from + insert.length }, scrollIntoView: true, userEvent: insert.length ? 'input.type' : 'delete.selection' })
    return true
  },
})

/** The word of an input method can't be kept from the page. So what is picked is taken out as the word
 * begins, also within one line: the browser would write the word into what is left of the signs there.
 * It has counted by then where its cursor will be behind the first letters, by the lines as they were: when
 * that is another place now, or before them, the cursor is put back behind them, before CodeMirror reads the
 * page. A box for SQL has this part alone: in it a bracket goes around what is picked. */
export const words = ViewPlugin.define((view) => {
  let seen: MutationObserver | null = null
  let told: MutationRecord[] = []
  const ends = () => {
    window.removeEventListener('input', came, true)
    seen?.disconnect()
    seen = null
  }
  const came = (event: Event) => {
    const letters = (event as InputEvent).data ?? ''
    const nodes = [...told, ...seen?.takeRecords() ?? []].flatMap(({ addedNodes, target }) => [target, ...addedNodes]).filter((node) => node instanceof Text && node.isConnected)
    ends()
    const node = letters ? nodes.find((one) => one.nodeValue?.includes(letters)) : undefined
    const root = view.root as Document // Edge and Chrome tell of the selection in a shadow tree there alone
    const selection = root.getSelection ? root.getSelection() : document.getSelection()
    if (!node || !selection) return
    const begin = node.nodeValue?.lastIndexOf(letters) ?? 0
    const isBefore = selection.focusNode === node && selection.focusOffset <= begin
    if (isBefore || !nodes.includes(selection.focusNode as Node)) selection.collapse(node, begin + letters.length)
  }
  return {
    begins() {
      const { readOnly, selection: { main: { empty, from, to } } } = view.state
      if (empty || readOnly) return
      view.dispatch({ changes: { from, to }, selection: { anchor: from }, userEvent: 'input' })
      ends()
      told = []
      seen = new MutationObserver((more) => { told.push(...more) }) // before `came`, when another one listens too
      seen.observe(view.contentDOM, { subtree: true, childList: true, characterData: true })
      window.addEventListener('input', came, true) // before all others: CodeMirror reads the page as the first of them is done
    },
    destroy: ends,
  }
}, {
  eventObservers: {
    compositionstart() { this.begins() },
    compositionend() { this.destroy() },
  },
})

/** Before the part that draws the lines (`preview.ts`): it draws them once more without what was picked,
 * and then not before the word is done. */
export const picked = [letters, words]
