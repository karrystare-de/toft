// What a document's page does with it, but for writing its text (`keeper.ts`).
import type { ShallowRef } from 'vue'
import { type Failure, inLevel, post } from '../../api'
import { near } from '../../days'
import type { Todo } from '../../editor/ticks'
import { inWords, many, visible } from '../../text'
import { midnight } from '../../time'
import { undoRun } from '../../undoing'
import type { Run, Told } from '../../undos'
import { useDocumentChanges } from './changes'
import type { Keeper } from './keeper'
import { type Document, type MadeTask, type MissingSections, type Renamed, type Saved, titleOf } from './shapes'

export type DocumentActs = ReturnType<typeof useActs>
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

  async function rename(to: string, _: string, refused: (why: Failure) => void): Promise<boolean> {
    const was = title()
    // what can't be kept now stops no rename: it is sent with the new title in its links
    const sent = () => first().catch(() => {})
    return to === was || await inTurn<Renamed>(id(), ['rename', { to }], ({ changed }) => ({
      text: `“${was}” is called “${to}” now${changed ? `, in the text of ${changed} document${changed === 1 ? '' : 's'} too` : ''} (docs.rename).`,
    }), { first: sent, rewrites: true, refused })
  }
  const setKind = (kind: string) => change(
    id(), ['kind', { kind }],
    () => ({ text: `“${title()}” is ${/^[aeiou]/.test(kind) ? 'an' : 'a'} ${kind} now (docs.set_kind).` }),
    { first, rewrites: true },
  )
  function setFields(fields: Record<string, string>) {
    const said = Object.entries(fields).map(([field, value]) => `${field} ${value}`).join(', ')
    return change(id(), ['fields', { fields }], () => ({ text: `“${title()}”: ${said} (docs.set_fields).` }))
  }
  /** Move a design to a stage, after a move that is being made: who presses two means the second.
   * `known`: what is still open of it was shown before. */
  const moveTo = (stage: string, known: readonly string[] = []) => inTurn(
    id(), ['fields', { fields: { stage } }], () => ({ text: `“${title()}”: stage ${inWords(stage)} (docs.set_fields).` }), { known },
  )
  const toggleArchive = () => (document.value?.status === 'archived'
    ? change(id(), ['unarchive'], () => ({ text: `“${title()}” is in lists again (docs.unarchive).` }))
    : change(id(), ['archive'], () => ({ text: `Archived “${title()}”: it leaves the lists, and keeps its links (docs.archive).` })))
  const trash = () => change(
    id(), ['delete'],
    () => ({ text: `Moved “${title()}” to the trash: it can be restored for 30 days (docs.delete).` }), { first },
  )
  async function restore(as_?: string, _?: string, refused?: (why: Failure) => void): Promise<boolean> {
    const done = await change(id(), ['restore', as_ ? { as_ } : {}], () => ({ text: `“${as_ ?? title()}” is back (docs.restore).` }), { refused })
    if (done) keeper.value?.again().catch(() => {}) // what was typed before it went
    return done
  }
  const restoreVersion = (version: number) => change<Saved>(
    id(), ['save', { from_version: version }],
    (saved) => (saved.new
      ? { text: `The document has the text of version ${version} again, as version ${saved.version} (docs.save).` }
      : { text: `The document has the text of version ${version} already.`, same: true }),
    { first, rewrites: true },
  )
  /** The sections of its template that it has not, counted once what was typed is kept. */
  async function missing(): Promise<MissingSections> {
    await first()
    return await post<MissingSections>(inLevel(level(), 'documents', id(), 'add_sections'), { dry_run: true })
  }
  const addSections = (sections: string[], refused: (failure: Failure) => void) => change<MissingSections>(
    id(), ['add_sections', { sections }],
    ({ added }) => ({ text: `Added ${many(added, 'section')} to “${title()}” (docs.add_sections).` }),
    { first, rewrites: true, refused },
  )
  let put = -1 // the edit of the last line that was changed here
  /** The task that was made last, in which text and after how many changes of its writer's, for `undoTask`. */
  let last: { by: Keeper; changes: number; run: Promise<Run | undefined> } | null = null
  /** Make a task of a line of its checklist, once what was typed is kept. */
  async function makeTask(todo: Todo): Promise<boolean> {
    const by = keeper.value
    if (making.value || !by) return false
    let run: Run | undefined
    const asked = change<MadeTask & Told>(
      id(), ['make_task', { ...todo }],
      ({ task_title, due, edit, runs_made }) => {
        run = runs_made?.[0]
        put = edit
        return { text: `Made the task “${visible(task_title)}”${due ? `, due ${near(due, midnight())}` : ''} (docs.make_task).` }
      },
      { first, rewrites: true, undoing: () => { last = null }, undone: ({ edit = put }) => { put = edit } },
    )
    const its = last = { by, changes: by.changes(), run: asked.then(() => run) }
    if (!await asked && last === its) last = null // refused: there is nothing to take back
    return !!run
  }
  /** Ctrl+Z in the text straight after its key, also while the task is being made: both go back, the task and
   * the link, and no word that was typed before. False when something was typed since: it is the text's then. */
  function undoTask(): boolean {
    const its = last
    last = null
    if (!its || its.by !== keeper.value || its.by.changes() !== its.changes) return false
    void its.run.then((run) => { if (run) void undoRun(run, null, () => undefined) })
    return true
  }
  return {
    makeTask, undoTask, missing, addSections, making, rename, setKind, setFields, moveTo, toggleArchive, trash, restore, restoreVersion,
    /** Whether another text that comes now may be of a change made here. */
    isRewriting: () => rewrites > 0,
    /** Whether a line was changed here since the edit `edit`: what a text that is older gets is no news. */
    hasPut: (edit: number) => edit < put,
  }
}
