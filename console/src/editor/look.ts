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
import { codeInText } from './code'

const data = defineLanguageFacet()
const markdown = parser.configure([GFM, codeInText, { props: [languageDataProp.add((type) => (type.isTop ? data : undefined))] }])

export const signs = HighlightStyle.define([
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
  // a block of code, in the colours that SQL has in a query (`sql.ts`)
  { tag: [tags.keyword, tags.definitionKeyword, tags.moduleKeyword], color: 'var(--run-ink)' },
  { tag: [tags.string, tags.special(tags.string), tags.regexp], color: 'var(--good-ink)' },
  { tag: [tags.number, tags.bool, tags.null, tags.atom], color: 'var(--warn-ink)' },
  { tag: [tags.propertyName, tags.definition(tags.variableName), tags.meta], color: 'var(--dry-ink)' },
])

/** Markdown with GitHub's tables, checklists and struck text. */
export const marked = (): Extension => [new Language(data, markdown, [], 'markdown'), syntaxHighlighting(signs)]

export const look = EditorView.theme({
  '&': { height: '100%', color: 'var(--ink)', backgroundColor: 'var(--paper)', fontSize: '14px' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': { fontFamily: 'inherit', lineHeight: '1.6', overflow: 'auto' },
  '.cm-content': { padding: '12px 0 40px', caretColor: 'var(--accent)' },
  '.cm-content.cm-lineWrapping': { minWidth: '0' }, // a wide table goes over the edge, which it is scrolled to, and the words wrap at it
  '.cm-line': { padding: '0 20px 0 10px' },
  '.cm-gutters': { backgroundColor: 'var(--paper)', color: 'var(--muted)', border: '0', fontFamily: 'var(--mono)', fontSize: '11px', lineHeight: '23px' },
  // the line under a table's head is as high as a line on the page: its number has no room there
  '.cm-lineNumbers .cm-gutterElement': { minWidth: '34px', padding: '0 6px 0 8px', overflow: 'hidden' },
  '.cm-activeLine': { backgroundColor: 'var(--tint)' },
  '.cm-activeLineGutter': { backgroundColor: 'var(--tint)', color: 'var(--accent-strong)' },
  '.cm-specialChar': { color: 'var(--bad)' },
  '.cm-mention': { color: 'var(--accent)', textDecoration: 'underline', textDecorationColor: 'var(--line-strong)', textUnderlineOffset: '3px' },
  '.cm-quote': { boxShadow: 'inset 3px 0 var(--line-strong)' },
  '.cm-callout': { '--of': 'var(--accent-strong)', boxShadow: 'inset 3px 0 var(--of)', backgroundColor: 'color-mix(in srgb, var(--of) 6%, var(--paper))' },
  '.cm-callout.is-tip': { '--of': 'var(--good-ink)' },
  '.cm-callout.is-important': { '--of': 'var(--dry-ink)' },
  '.cm-callout.is-warning': { '--of': 'var(--warn-ink)' },
  '.cm-callout.is-caution': { '--of': 'var(--bad)' },
  '.cm-callout-name': { color: 'var(--of)', fontSize: '12.5px', fontWeight: '600' },
  '.cm-tick': { width: '14px', height: '14px', margin: '0 2px 0 0', verticalAlign: '-2px', accentColor: 'var(--accent)', cursor: 'pointer' },
  '.cm-done, .cm-done *': { color: 'var(--muted)', textDecoration: 'line-through' },
  '.cm-code-word': { padding: '1px 3px', borderRadius: '4px', backgroundColor: 'var(--soft)' },
  '.cm-bullet': { position: 'relative', color: 'transparent' },
  '.cm-bullet::before': { content: '"•"', position: 'absolute', left: '0', color: 'var(--ink-2)' },
  '.cm-sign, .cm-bar': { color: 'var(--muted)' },
  '.cm-address': { color: 'var(--accent)', textDecoration: 'underline' },
  '.cm-rule:not(.is-bare), .cm-rule:not(.is-bare) *': { color: 'transparent' },
  '.cm-rule:not(.is-bare)': { background: 'linear-gradient(var(--line-strong), var(--line-strong)) no-repeat 0 50% / 100% 1px' },
  '.cm-code': { fontFamily: 'var(--mono)', fontSize: '12.5px', backgroundColor: 'var(--soft)' },
  '.cm-code.is-first': { position: 'relative' },
  '.cm-copy': { position: 'absolute', top: '1px', right: '8px', height: '18px', padding: '0 7px', border: '1px solid var(--line-strong)', borderRadius: '5px', backgroundColor: 'var(--paper)', color: 'var(--ink-2)', font: '11px/1 Inter, system-ui, sans-serif', cursor: 'pointer' },
  '.sql-word': { color: 'var(--run-ink)' },
  '.sql-text': { color: 'var(--good-ink)' },
  '.sql-number': { color: 'var(--warn-ink)' },
  '.sql-bind': { color: 'var(--dry-ink)' },
  '.sql-comment': { color: 'var(--muted)' },
  '.cm-tooltip': { border: '1px solid var(--line-strong)', borderRadius: '8px', backgroundColor: 'var(--paper)', boxShadow: '0 6px 20px var(--shade-soft)', zIndex: '40' },
  '.cm-menu': { minWidth: '230px', padding: '4px', fontSize: '13px' },
  '.cm-menu [role=listbox]': { maxHeight: '320px', overflowY: 'auto' },
  '.cm-menu-foot': { padding: '4px 10px', color: 'var(--muted)' },
  '.cm-menu [role=option]': { display: 'flex', justifyContent: 'space-between', gap: '16px', padding: '4px 10px', borderRadius: '5px', cursor: 'pointer' },
  '.cm-menu [role=option]:hover': { backgroundColor: 'var(--soft)' },
  '.cm-menu [aria-selected=true]': { backgroundColor: 'var(--picked)', color: 'var(--accent-strong)' },
  '.cm-menu code': { color: 'var(--muted)', font: '12px/1.6 var(--mono)' },
  '.cm-tooltip.cm-links': { zIndex: '61', maxWidth: 'min(480px, calc(100vw - 32px))' }, // over a notice, as it is typed on
  '.cm-peek': { display: 'flex', flexDirection: 'column', gap: '3px', boxSizing: 'border-box', width: '300px', maxWidth: 'calc(100vw - 16px)', padding: '10px 12px', overflow: 'hidden', overflowWrap: 'anywhere', fontSize: '12.5px', lineHeight: '1.45', cursor: 'pointer' },
  '.cm-peek.is-nowhere': { cursor: 'default' },
  '.cm-peek .is-title': { fontSize: '13px' },
  '.cm-peek :is(.is-about, .is-foot)': { color: 'var(--muted)', fontSize: '11.5px' },
  '.cm-peek pre': { margin: '3px 0', font: 'inherit', whiteSpace: 'pre-wrap' },
  '.cm-peek .is-code': { fontFamily: 'var(--mono)', fontSize: '11.5px' },
  '.cm-peek .is-note': { color: 'var(--ink-2)' },
  '.cm-links code': { flex: 'none' },
  '.cm-tooltip.cm-names': { zIndex: '61', maxWidth: 'min(560px, calc(100vw - 32px))' }, // over a notice, which stands at the end of the window for a while
  ':is(.cm-links, .cm-names) [role=option]': { overflowWrap: 'anywhere' },
  '.cm-names code': { flex: 'none', maxWidth: '50%', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  '.cm-line.cm-row': { display: 'table-row', position: 'relative', left: '10px' },
  '.cm-cell': { display: 'table-cell', padding: '3px 8px 3px 4px', borderRight: '1px solid var(--line)', borderBottom: '1px solid var(--line)', whiteSpace: 'pre-wrap', overflowWrap: 'break-word', fontSize: '13px' },
  '.cm-cell:first-child': { borderLeft: '1px solid var(--line)' },
  '.is-head .cm-cell': { borderTop: '1px solid var(--line)', backgroundColor: 'var(--soft)', fontWeight: '600' },
  '.cm-row:not(.is-bare) :is(.cm-bar, .cm-bar *)': { color: 'transparent' },
  '.cm-row.is-rule:not(.is-bare) :is(.cm-cell, .cm-cell *)': { fontSize: '1px', lineHeight: '2px', paddingBlock: '0', color: 'transparent' },
  '.cm-cell.is-right': { textAlign: 'right' },
  '.cm-cell.is-center': { textAlign: 'center' },
  '.cm-elsewhere': { color: 'var(--muted)' },
  '.cm-shows': { display: 'block', width: 'fit-content', maxWidth: '100%', padding: '4px 0 8px', color: 'var(--ink)' },
  '.cm-shows-card, .cm-shows-picture': { color: 'inherit !important', textDecoration: 'none' },
  // a picture is as it was made, and most that let the ground through were made for a light one
  '.cm-shows-picture img': { colorScheme: 'light', forcedColorAdjust: 'none', backgroundColor: 'var(--paper)', display: 'block', maxWidth: '100%', maxHeight: '360px', border: '1px solid var(--line)', borderRadius: '6px' },
  '.cm-shows-card': { display: 'flex', alignItems: 'center', gap: '10px', padding: '8px 12px', border: '1px solid var(--line)', borderRadius: '8px', backgroundColor: 'var(--soft)', fontSize: '13px', lineHeight: '1.4' },
  '.cm-shows-card b': { overflowWrap: 'anywhere' },
  '.cm-shows-card > :last-child': { color: 'var(--muted)', whiteSpace: 'nowrap' },
  '.cm-shows-sign': { flex: 'none', minWidth: '40px', padding: '5px 3px', borderRadius: '4px', textAlign: 'center', font: '600 10.5px/1.15 var(--mono)' },
  '.cm-shows-line': { display: 'flex', alignItems: 'center', gap: '10px', padding: '8px 12px', border: '1px dashed var(--warn-line)', borderRadius: '8px', backgroundColor: 'var(--warn-paper)', fontSize: '13px', lineHeight: '1.4' },
  '.cm-shows-line a': { flex: 'none' },
  '.cm-shows-card.of-preset': { flexWrap: 'wrap', gap: '4px 12px' },
  '.cm-shows-card .cm-shows-run': { marginLeft: 'auto', padding: '2px 10px', border: '1px solid var(--line-strong)', borderRadius: '6px', backgroundColor: 'var(--paper)', color: 'var(--ink)', fontWeight: '600', textDecoration: 'none' },
  '.cm-shows-card .cm-shows-run:hover': { borderColor: 'var(--accent)', color: 'var(--accent-strong)' },
  '.cm-shows-card code': { font: '12px/1.4 var(--mono)', color: 'var(--ink-2)', overflowWrap: 'anywhere' },
  '.cm-shows-card .cm-shows-ran': { display: 'inline-flex', alignItems: 'center', gap: '6px', color: 'var(--muted)', whiteSpace: 'nowrap' },
  // how a run went, as `StatusDot` has it, whose styles don't reach in here (`tests/dots.test.ts` holds both alike)
  '.cm-dot': { flex: 'none', width: '8px', height: '8px', borderRadius: '50%', backgroundColor: 'var(--sign)' },
  '.cm-dot:is(.ran-success)': { backgroundColor: 'var(--good)' },
  '.cm-dot:is(.ran-failed)': { backgroundColor: 'var(--bad)' },
  '.cm-dot:is(.ran-running)': { backgroundColor: 'var(--accent)' },
  '.cm-dot:is(.ran-partial, .ran-interrupted)': { backgroundColor: 'var(--warn)' },
  '.cm-dot:is(.ran-dry_run)': { backgroundColor: 'var(--dry)' },
  // what CodeMirror puts after a widget would be a line of its own under it
  '.cm-shows + :is(.cm-widgetBuffer, br)': { display: 'none' },
  '.cm-shows a': { color: 'var(--accent-strong)' },
  '.cm-dropCursor': { borderLeft: '2px solid var(--accent)' },
  // no margin at its edges: CodeMirror measures a line without it, and a click would land beside its place
  '.cm-diagram': { padding: '4px 10px 0 0' },
  '.cm-diagram > div': { padding: '8px 10px', border: '1px solid var(--line)', borderRadius: '8px', backgroundColor: 'var(--soft)', overflowX: 'auto' },
  // a drawing has the colours that Mermaid gave it for the look, so it has a ground of its own to stand on:
  // where the computer sets the colours (forced colours), it would not be seen on what is there
  '.cm-diagram > div > div': { display: 'grid', gridTemplateColumns: '100%' },
  '.cm-diagram img': { gridArea: '1 / 1', maxWidth: '100%', height: 'auto', colorScheme: 'light', backgroundColor: 'var(--drawing)', forcedColorAdjust: 'none' },
  '.cm-diagram .is-dark': { colorScheme: 'dark', pointerEvents: 'none' },
  '@media print': { '.cm-diagram .is-dark': { display: 'none' } },
  '.cm-diagram .is-old': { opacity: '.45' },
  '.cm-diagram p': { margin: '0', fontSize: '12.5px', color: 'var(--ink-2)', overflowWrap: 'anywhere' },
  '.cm-panels': { backgroundColor: 'var(--soft)', color: 'var(--ink)', borderColor: 'var(--line)' },
  '.cm-panels.cm-panels-top': { borderBottom: '1px solid var(--line)' },
  '.cm-search': { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px 8px', padding: '8px 34px 8px 12px !important', fontSize: '12.5px' },
  '.cm-search br': { flexBasis: '100%', content: '""' },
  '.cm-textfield': { height: '28px', margin: '0 !important', padding: '0 8px', border: '1px solid var(--line-strong)', borderRadius: '6px', backgroundColor: 'var(--paper)', font: 'inherit' },
  '.cm-textfield::placeholder': { color: 'var(--muted)', opacity: '1' },
  '.cm-button': { height: '28px', margin: '0 !important', padding: '0 10px', border: '1px solid var(--line-strong)', borderRadius: '6px', backgroundImage: 'none', backgroundColor: 'var(--paper)', color: 'var(--ink)', font: 'inherit', cursor: 'pointer' },
  '.cm-button:active': { backgroundImage: 'none', backgroundColor: 'var(--inset)' },
  '.cm-search label': { display: 'inline-flex', alignItems: 'center', gap: '4px', margin: '0 !important', fontSize: 'inherit !important' },
  '.cm-search button[name=close]': { width: '24px', height: '24px', top: '8px !important', right: '6px !important', fontSize: '16px' },
  ':is(button, input):focus-visible': { outline: '2px solid var(--accent)', outlineOffset: '1px' },
  // what was found, by a search or by its own find, in whatever it stands: a link, code with a ground of its own
  '.cm-selectionMatch': { backgroundColor: 'var(--same)' },
  '.cm-lit, .cm-lit *, .cm-searchMatch, .cm-searchMatch *': { backgroundColor: 'var(--found)' },
  '.cm-lit-now, .cm-lit-now *, .cm-searchMatch-selected, .cm-searchMatch-selected *': { backgroundColor: 'var(--found-now)', color: 'var(--ink)' },
  '.cm-lit-now': { outline: '1px solid var(--accent)' },
  '@media (forced-colors: active)': { // the reader's own colours, and no ground of ours: a line tells what is lit
    '.cm-lit, .cm-searchMatch': { textDecoration: 'underline' },
    '.cm-lit-now, .cm-searchMatch-selected': { outline: '3px solid Highlight' },
  },
})
