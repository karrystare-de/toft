// How a document's Markdown looks while it is written: its headings larger, its signs quieter. It
// is only looked at, never changed or run. The page's colours reach in here by their names; its
// styles don't, as the editor is a tree of its own (`editor.ts`).
import {
  defineLanguageFacet, HighlightStyle, Language, languageDataProp, syntaxHighlighting,
} from '@codemirror/language'
import type { Extension } from '@codemirror/state'
import { EditorView } from '@codemirror/view'
import { tags } from '@lezer/highlight'
import { GFM, parser } from '@lezer/markdown'

const data = defineLanguageFacet()
const markdown = parser.configure([GFM, { props: [languageDataProp.add((type) => (type.isTop ? data : undefined))] }])

const signs = HighlightStyle.define([
  { tag: tags.heading1, fontSize: '19px', fontWeight: '700' },
  { tag: tags.heading2, fontSize: '17px', fontWeight: '700' },
  { tag: tags.heading3, fontSize: '15px', fontWeight: '700' },
  { tag: [tags.heading4, tags.heading5, tags.heading6, tags.strong], fontWeight: '700' },
  { tag: tags.emphasis, fontStyle: 'italic' },
  { tag: tags.strikethrough, textDecoration: 'line-through' },
  { tag: tags.monospace, fontFamily: 'var(--mono)', fontSize: '12.5px' },
  { tag: [tags.link, tags.url], color: 'var(--accent)' },
  { tag: tags.quote, color: 'var(--ink-2)' },
  { tag: [tags.processingInstruction, tags.contentSeparator, tags.labelName], color: 'var(--muted)', fontWeight: '400' },
  { tag: [tags.comment, tags.character, tags.escape], color: 'var(--muted)' },
])

/** Markdown with GitHub's tables, checklists and struck text. */
export const marked = (): Extension => [new Language(data, markdown, [], 'markdown'), syntaxHighlighting(signs)]

export const look = EditorView.theme({
  '&': { height: '100%', color: 'var(--ink)', backgroundColor: 'var(--white)', fontSize: '14px' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': { fontFamily: 'inherit', lineHeight: '1.6', overflow: 'auto' },
  '.cm-content': { padding: '12px 0 40px', caretColor: 'var(--accent)' },
  '.cm-line': { padding: '0 20px 0 10px' },
  '.cm-gutters': { backgroundColor: 'var(--white)', color: 'var(--muted)', border: '0', fontFamily: 'var(--mono)', fontSize: '11px', lineHeight: '23px' },
  '.cm-lineNumbers .cm-gutterElement': { minWidth: '34px', padding: '0 6px 0 8px' },
  '.cm-activeLine': { backgroundColor: '#f3f5fb' },
  '.cm-activeLineGutter': { backgroundColor: '#f3f5fb', color: 'var(--accent-dark)' },
  '.cm-specialChar': { color: 'var(--bad)' },
  '.cm-mention': { color: 'var(--accent)', textDecoration: 'underline', textDecorationColor: 'var(--line-strong)', textUnderlineOffset: '3px' },
  '.cm-shows': { display: 'block', width: 'fit-content', maxWidth: '100%', padding: '4px 0 8px', color: 'var(--ink)' },
  '.cm-shows-card, .cm-shows-picture': { color: 'inherit !important', textDecoration: 'none' },
  '.cm-shows-picture img': { display: 'block', maxWidth: '100%', maxHeight: '360px', border: '1px solid var(--line)', borderRadius: '6px' },
  '.cm-shows-card': { display: 'flex', alignItems: 'center', gap: '10px', padding: '8px 12px', border: '1px solid var(--line)', borderRadius: '8px', backgroundColor: 'var(--soft)', fontSize: '13px', lineHeight: '1.4' },
  '.cm-shows-card b': { overflowWrap: 'anywhere' },
  '.cm-shows-card > :last-child': { color: 'var(--muted)', whiteSpace: 'nowrap' },
  '.cm-shows-sign': { flex: 'none', minWidth: '40px', padding: '5px 3px', borderRadius: '4px', textAlign: 'center', font: '600 10.5px/1.15 var(--mono)' },
  '.cm-shows-line': { display: 'flex', alignItems: 'center', gap: '10px', padding: '8px 12px', border: '1px dashed #b9a06e', borderRadius: '8px', backgroundColor: '#fffbf3', fontSize: '13px', lineHeight: '1.4' },
  // what CodeMirror puts after a widget would be a line of its own under it
  '.cm-shows + :is(.cm-widgetBuffer, br)': { display: 'none' },
  '.cm-shows a': { color: 'var(--accent-dark)' },
  '.cm-dropCursor': { borderLeft: '2px solid var(--accent)' },
  // no margin at its edges: CodeMirror measures a line without it, and a click would land beside its place
  '.cm-diagram': { padding: '4px 10px 0 0' },
  '.cm-diagram > div': { padding: '8px 10px', border: '1px solid var(--line)', borderRadius: '8px', backgroundColor: 'var(--soft)', overflowX: 'auto' },
  // a drawing has the colours that Mermaid gave it, so it has a light ground of its own to stand on:
  // in a dark look, and where the computer sets the colours (forced colours), it would not be seen
  '.cm-diagram img': { display: 'block', maxWidth: '100%', height: 'auto', backgroundColor: '#fafaf8', forcedColorAdjust: 'none' },
  '.cm-diagram .is-old': { opacity: '.45' },
  '.cm-diagram p': { margin: '0', fontSize: '12.5px', color: 'var(--ink-2)', overflowWrap: 'anywhere' },
  '.cm-panels': { backgroundColor: 'var(--soft)', color: 'var(--ink)', borderColor: 'var(--line)' },
  '.cm-panels.cm-panels-top': { borderBottom: '1px solid var(--line)' },
  '.cm-search': { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px 8px', padding: '8px 34px 8px 12px !important', fontSize: '12.5px' },
  '.cm-search br': { flexBasis: '100%', content: '""' },
  '.cm-textfield': { height: '28px', margin: '0 !important', padding: '0 8px', border: '1px solid var(--line-strong)', borderRadius: '6px', backgroundColor: 'var(--white)', font: 'inherit' },
  '.cm-button': { height: '28px', margin: '0 !important', padding: '0 10px', border: '1px solid var(--line-strong)', borderRadius: '6px', backgroundImage: 'none', backgroundColor: 'var(--white)', color: 'var(--ink)', font: 'inherit', cursor: 'pointer' },
  '.cm-search label': { display: 'inline-flex', alignItems: 'center', gap: '4px', margin: '0 !important', fontSize: 'inherit !important' },
  '.cm-search button[name=close]': { width: '24px', height: '24px', top: '8px !important', right: '6px !important', fontSize: '16px' },
  ':is(button, input):focus-visible': { outline: '2px solid var(--accent)', outlineOffset: '1px' },
  '.cm-searchMatch': { backgroundColor: '#ffe9a8' },
  '.cm-searchMatch-selected': { backgroundColor: '#ffc95c' },
})
