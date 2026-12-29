// What a file's page does with it: each a run of its own, with a notice and its Undo.
import { computed, ref, shallowRef } from 'vue'
import { type Failure, inLevel, post } from '../../api'
import { meanwhile, useChanges } from '../../changes'
import { askBeforeLosing } from '../../unsaved'
import { many as counted } from '../../text'
import { useDocumentChanges } from '../documents/changes'
import { bareOf, briefly, type LibraryFile, type Plan, type PlacedUse } from './shapes'

/** Why a title was not taken, and one that is free, when another file has it. `anyway`: documents
 * show another file by it, and it is given when its reader means that. */
export interface Taken { failure: Failure; free: string | null; anyway: boolean }
interface Renamed { title: string; was: string; changed: number }

/** Those of `uses` that show the file, where a document that is in the trash shows nothing. */
export const showing = (uses: readonly PlacedUse[]): PlacedUse[] => uses.filter(({ shows }) => shows)

export function useActs({ level, file, now }: { level: () => string; file: () => LibraryFile | null; now: () => Promise<unknown> }) {
  const { change, inTurn, making: changing } = useDocumentChanges(level, now, undefined, 'library')
  const artifact = useChanges(level, now)
  const { change: changeArtifact, making: marking } = artifact
  const making = computed(() => changing.value ?? marking.value)
  const id = () => file()?.id ?? ''
  const title = () => bareOf(file()?.title ?? '')

  const taken = shallowRef<Taken | null>(null)
  let tries = 0
  /** Say why `asked` was not taken, and which title is free: the server numbers it. */
  async function refuse(failure: Failure, asked: string): Promise<void> {
    const mine = (tries += 1)
    const anyway = failure.code === 'LIBRARY_FILE_TITLE_SHOWN'
    taken.value = { failure, free: null, anyway }
    if (!anyway && failure.code !== 'LIBRARY_FILE_EXISTS') return
    const files = [{ name: file()?.name ?? asked, bytes: 0, title: asked }]
    const plan = await post<Plan>(inLevel(level(), 'library', 'plan'), { files }).catch(() => null)
    if (mine === tries && taken.value) taken.value = { failure, free: plan?.files[0]?.free ?? null, anyway }
  }
  /** The form that asked for it hears why too: its reader may have left it. */
  const heard = (asked: string, refused?: (why: Failure) => void) => (failure: Failure): void => {
    refused?.(failure)
    void refuse(failure, asked)
  }
  function forgive(): void {
    tries += 1
    taken.value = null
  }

  /** One that took its title over (`takeOver`) has no Undo: under its old title it would leave the
   * documents that showed another file with this one. */
  async function rename(to: string, takeOver = false, refused?: (why: Failure) => void): Promise<boolean> {
    const was = title()
    forgive()
    return to === was || await change<Renamed>(id(), ['rename', { to, ...(takeOver && { take_over: true }) }], ({ changed }) => {
      const text = `${briefly(was)} is called ${briefly(to)} now${changed ? `, in the text of ${counted(changed, 'document')} too` : ''} (docs.library_rename).`
      return { text }
    }, { refused: heard(to, refused) })
  }
  /** After what is being changed: it was typed, and is not to be lost. */
  const setSource = (source: string, began?: string) => inTurn<{ changed: boolean; was: string | null }>(id(), ['source', { source }], ({ changed, was }) => ({
    text: (source ? `The source of ${briefly(title())} is “${shortly(source)}” now (docs.library_set_source).` : `${briefly(title())} has no source any more (docs.library_set_source).`)
      + meanwhile(was ?? '', began, was ? `it was “${shortly(was)}”` : 'it had none'),
    same: !changed,
  }))
  const toggleArchive = () => (file()?.status === 'archived'
    ? changeArtifact(['artifacts', id(), 'status'], { status: 'active' }, `${briefly(title())} is in the list again (artifacts.set_status).`)
    : changeArtifact(['artifacts', id(), 'status'], { status: 'archived' }, `Archived ${briefly(title())}: it leaves the list, and the documents that name it still show it (artifacts.set_status).`))
  const trash = () => {
    const uses = showing(file()?.uses ?? []).length
    const place = uses ? ` ${counted(uses, 'document')} ${uses === 1 ? 'shows it, and says' : 'show it, and say'} so in its place.` : ''
    return change(id(), ['delete'], () => ({
      text: `Moved ${briefly(title())} to the trash: it can be restored for 30 days.${place} (docs.library_delete)`,
    }))
  }
  function restore(as_?: string, takeOver = false, refused?: (why: Failure) => void): Promise<boolean> {
    const to = as_ ?? title()
    forgive()
    return change(id(), ['restore', { ...(as_ && { as_ }), ...(takeOver && { take_over: true }) }], () => ({ text: `${briefly(to)} is back (docs.library_restore).` }), {
      refused: heard(to, refused),
    })
  }
  return { making, taken, forgive, rename, setSource, toggleArchive, trash, restore, artifact }
}
const shortly = (source: string): string => (source.length > 80 ? `${source.slice(0, 78)}…` : source)
export type Acts = ReturnType<typeof useActs>

/** A text field that is kept as it is left: what the server has, until it is typed in. What it
 * refuses stays in the field. */
export function useLeft(was: () => string, keep: (text: string, began: string) => Promise<boolean>) {
  const typed = ref<string | null>(null)
  let began = ''
  const text = computed({
    get: () => typed.value ?? was(),
    set: (now) => {
      if (typed.value === null) began = was()
      typed.value = now
    },
  })
  const dirty = computed(() => typed.value !== null && typed.value.trim() !== was())
  askBeforeLosing(() => dirty.value)
  async function leave(): Promise<void> {
    const now = typed.value?.trim()
    if (now !== undefined && now !== was() && !await keep(now, began)) return
    if (typed.value?.trim() === now) typed.value = null // it was not typed in since
  }
  return { text, dirty, leave, drop: () => { typed.value = null } }
}
