// What a document's page does with it, but for writing its text (`keeper.ts`).
import type { ShallowRef } from 'vue'
import { inWords } from '../../text'
import { useDocumentChanges } from './changes'
import type { Keeper } from './keeper'
import { type Document, type Renamed, type Saved, titleOf } from './shapes'

interface Page {
  level: () => string
  document: ShallowRef<Document | null>
  keeper: ShallowRef<Keeper | null>
  /** Ask what the document is now. */
  now: () => Promise<void>
}
export function useActs({ level, document, keeper, now }: Page) {
  let rewrites = 0 // the changes made here, now, that give it another text
  const { change, inTurn, making } = useDocumentChanges(level, now, async (make) => {
    rewrites += 1
    try {
      return await make()
    } finally {
      rewrites -= 1
    }
  })
  const id = () => document.value?.id ?? ''
  const title = () => (document.value ? titleOf(document.value) : '')
  /** Have what was typed kept before a change that is about the text. */
  const first = async () => { await keeper.value?.flush() }

  async function rename(to: string): Promise<boolean> {
    const was = title()
    // what can't be kept now stops no rename: it is sent with the new title in its links
    const sent = () => first().catch(() => {})
    return to === was || await change<Renamed>(id(), ['rename', { to }], ({ changed }) => ({
      text: `“${was}” is called “${to}” now${changed ? `, in the text of ${changed} document${changed === 1 ? '' : 's'} too` : ''} (docs.rename).`,
      back: ['rename', { to: was }], left: { title: to },
    }), { first: sent, rewrites: true })
  }
  const setKind = (kind: string) => change<{ was: string }>(
    id(), ['kind', { kind }],
    ({ was }) => ({ text: `“${title()}” is ${/^[aeiou]/.test(kind) ? 'an' : 'a'} ${kind} now (docs.set_kind).`, back: ['kind', { kind: was }], left: { kind } }),
    { first, rewrites: true },
  )
  function setFields(fields: Record<string, string>) {
    const was = Object.fromEntries(Object.keys(fields).map((field) => [field, document.value?.fields[field] ?? '']))
    const said = Object.entries(fields).map(([field, value]) => `${field} ${value}`).join(', ')
    return change(id(), ['fields', { fields }], () => ({ text: `“${title()}”: ${said} (docs.set_fields).`, back: ['fields', { fields: was }], left: { fields } }))
  }
  /** Move a design to a stage, after a move that is being made: who presses two means the second. */
  function moveTo(stage: string): Promise<boolean> {
    let was = ''
    const first = async () => { was = document.value?.fields.stage ?? '' }
    return inTurn(id(), ['fields', { fields: { stage } }], () => ({ text: `“${title()}”: stage ${inWords(stage)} (docs.set_fields).`, back: ['fields', { fields: { stage: was } }], left: { fields: { stage } } }), { first })
  }
  const toggleArchive = () => (document.value?.status === 'archived'
    ? change(id(), ['unarchive'], () => ({ text: `“${title()}” is in lists again (docs.unarchive).`, back: ['archive'], left: { status: 'active' } }))
    : change(id(), ['archive'], () => ({ text: `Archived “${title()}”: it leaves the lists, and keeps its links (docs.archive).`, back: ['unarchive'], left: { status: 'archived' } })))
  const trash = () => change(
    id(), ['delete'],
    () => ({ text: `Moved “${title()}” to the trash: it can be restored for 30 days (docs.delete).`, back: ['restore'], left: { status: 'trashed' } }), { first },
  )
  async function restore(as_?: string): Promise<boolean> {
    const done = await change(id(), ['restore', as_ ? { as_ } : {}], () => ({ text: `“${as_ ?? title()}” is back (docs.restore).`, back: ['delete'], left: { status: 'active' } }))
    if (done) keeper.value?.again().catch(() => {}) // what was typed before it went
    return done
  }
  const restoreVersion = (version: number) => change<Saved>(
    id(), ['save', { from_version: version }],
    (saved) => (saved.new
      ? { text: `The document has the text of version ${version} again, as version ${saved.version} (docs.save).`, back: ['save', { from_version: saved.version - 1 }], left: { latest: saved.version, draft: false } }
      : { text: `The document has the text of version ${version} already.`, same: true }),
    { first, rewrites: true },
  )
  return {
    making, rename, setKind, setFields, moveTo, toggleArchive, trash, restore, restoreVersion,
    /** Whether another text that comes now may be of a change made here. */
    isRewriting: () => rewrites > 0,
  }
}
