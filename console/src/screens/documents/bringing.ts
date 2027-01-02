// Files that are pasted or dropped into a document's text: they go to the level's library, and the
// text shows them where they came to. That is one change, with one Undo. The text stays as it is
// until they are there, and when none can be added.
import { computed, onBeforeUnmount, shallowRef } from 'vue'
import { Failure, failureOf, inLevel, type Issue, post } from '../../api'
import type { Brought, Spot } from '../../editor/files'
import { labelOf } from '../../levels'
import { awayFrom, changed, NAMES_NOTHING, partly, tell, tellFailure } from '../../notices'
import { humanSize } from '../../size'
import { many as counted, visible } from '../../text'
import { wholeMoment } from '../../time'
import { inPage, type Told, type Undo } from '../../undos'
import { type Coming, queueOf, whyNot } from '../library/copying'
import { briefly } from '../library/shapes'
import { AT_ONCE, type Given, givenOf, weigh } from '../library/weighing'
import { flushed } from './keeper'

export interface Bringing extends Brought {
  spot: Spot
  how: 'pasted' | 'dropped'
}
/** A file that the text is to show, and how it came to be in the library. */
interface Ready extends Told { id: string; title: string; embed: string | null; came: 'added' | 'there' | 'restored' | 'back' }

const pictures = /^image\.(\w+)$/i // what a browser calls a picture that is no file
/** The name of a file: a pasted picture has none of its own, so it is the moment. */
const nameOf = (file: File, how: Bringing['how']): string => {
  const ending = how === 'pasted' && pictures.exec(file.name)?.[1]
  return ending ? `Pasted image ${wholeMoment(new Date().toISOString()).replaceAll(':', '.')}.${ending.toLowerCase()}` : file.name
}

/** What is said in another level of files whose page was left before they were sent. */
export const leftFrom = (level: string) => awayFrom(level, 'the page of a document was left before its files could be added.')

/** `id`: the document whose text they come to. */
export function useBringing(level: string, id: string, fixed: () => string | null | undefined) {
  const queue = queueOf(level)
  const library = `${labelOf(level)}’s library`
  const mine = shallowRef<readonly Coming[]>([])
  const left = new AbortController()
  onBeforeUnmount(() => { left.abort(); queue.stop(mine.value) })

  /** The file that is on its way now, when it takes a while. */
  const now = computed(() => {
    const going = queue.now.value
    if (!queue.long.value || !going || !mine.value.includes(going.file)) return null
    const { file: { title, bytes }, gone } = going
    const waiting = queue.waiting.value.filter((file) => mine.value.includes(file)).length
    return { title, part: bytes ? Math.floor((100 * gone) / bytes) : 0, waiting }
  })

  async function bring({ files, folders, spot, how }: Bringing): Promise<void> {
    const why = fixed()
    if (why) return tellFailure({ code: 'TEXT_READ_ONLY', message: 'This text takes no file.', hint: why }, undefined, NAMES_NOTHING)
    const issues: Issue[] = folders.map((name) => ({
      code: 'FOLDER_GIVEN', message: `${briefly(visible(name))} is a folder, which a page can’t read`, hint: 'Give the files in it.',
    }))
    if (files.length > AT_ONCE) {
      issues.push({ code: 'TOO_MANY_FILES', message: `${counted(files.length - AT_ONCE, 'file')} of them did not fit: ${AT_ONCE} go at once`, hint: 'Give the others after these.' })
    }
    const given = files.slice(0, AT_ONCE).map((file) => givenOf(file, nameOf(file, how)))
    const sayLeft = () => tell(`The page was left before ${wordsOf(given.map(({ title }) => title))} could be added.`, { on: leftFrom(level) })
    let most = 0
    try {
      if (given.length) ({ asks_above: most } = await weigh(level, given, left.signal))
    } catch (error) {
      if (left.signal.aborted) return given.length ? sayLeft() : undefined
      return tellFailure(failureOf(error))
    }
    if (left.signal.aborted) return sayLeft()
    // in the order they were given, whatever becomes of each
    const ready: (Ready | null)[] = given.map(() => null)
    const coming: Coming[] = []
    for (const [at, file] of given.entries()) {
      const there = file.said?.there
      if (there && !there.missing && there.status === 'trashed') ready[at] = await restored(there.id, there.title, there.embed, issues)
      else if (there && !there.missing) ready[at] = { ...there, came: 'there' }
      else {
        const no = refusedFor(file, most)
        if (no) issues.push(no)
        else coming[at] = { name: file.name, bytes: file.bytes, from: file.from, title: file.title, own: true, back: !!there, confirm: false }
      }
    }
    const going = Object.entries(coming)
    let stopped = 0
    if (going.length) {
      mine.value = [...mine.value, ...going.map(([, file]) => file)]
      const outcomes = await queue.bring(going.map(([, file]) => file))
      mine.value = mine.value.filter((file) => !outcomes.some((one) => one.file === file))
      issues.push(...whyNot(outcomes))
      outcomes.forEach(({ file, added, failure }, nth) => {
        const at = Number(going[nth]?.[0])
        if (added) ready[at] = { ...added, came: added.added ? 'added' : file.back ? 'back' : 'there' }
        else if (!failure) stopped += 1
      })
    }
    show(spot, ready.filter((one) => one !== null), issues, stopped)
  }

  /** Have the text show those that are `ready`, and say what came of all. */
  function show(spot: Spot, ready: Ready[], issues: Issue[], stopped: number): void {
    const links = [...new Set(ready.flatMap(({ embed }) => embed ?? []))]
    const put = !left.signal.aborted && links.length ? spot.put(links.join('\n')) : null
    // what goes back to the trash with Undo
    const fresh = ready.filter(({ came }) => came === 'added' || came === 'restored')
    const unlink = () => {
      if (put && !put.out()) {
        throw new Failure({
          code: 'TEXT_CHANGED', over: true,
          message: 'Nothing was undone: the text was changed there since, or its page is closed',
          hint: `Take ${links.length === 1 ? 'the link' : 'the links'} out of the text, and move ${fresh.length === 1 ? 'the file' : 'the files'} to the trash on the Library page.`,
        })
      }
    }
    const back = queue.unadd(fresh, `${fresh.length === 1 ? 'The file is' : 'The files are'} in the library’s trash for 30 days.`)
    const undo: Undo = !back.runs.length ? inPage(level, 'links to files were put in a document', async () => unlink()) : { ...back, async back(trash) {
      unlink()
      try {
        await flushed(level, id) // the console asks whether a text shows them still
        return await back.back(trash)
      } catch (error) {
        put?.again()
        throw error
      }
    } }
    if (!ready.length) {
      const what = issues.some(({ unsure }) => unsure) ? `What was added to ${library} is not known` : `Nothing was added to ${library}`
      if (issues.length) return partly(level, `${what}, and the text is as it was.`, issues)
      return tell(left.signal.aborted ? 'The page was left before a file was added: nothing was kept.' : 'Stopped: nothing was added, and the text is as it was.')
    }
    const all = ready.map(({ title }) => title)
    const end = put
      ? `, and the text shows ${all.length === 1 ? 'it' : 'them'}.`
      : left.signal.aborted ? ', but its page was left before the text showed it.' : ', but the text could not take the link: it is read-only now.'
    const text = said(ready) + end + (stopped ? ` ${counted(stopped, 'other')} ${stopped === 1 ? 'was' : 'were'} stopped.` : '')
    if (issues.length) partly(level, text, issues, undo)
    else changed(text, undo)
  }
  /** What came of them, by how they came. */
  function said(ready: Ready[]): string {
    const by = (how: Ready['came']) => ready.filter(({ came }) => came === how).map(({ title }) => title)
    const [added, there, restored, back] = [by('added'), by('there'), by('restored'), by('back')]
    return [
      added.length ? `Added ${wordsOf(added)} to ${library}` : '',
      there.length ? `${wordsOf(there)} ${there.length === 1 ? 'is' : 'are'} in ${library} already` : '',
      restored.length ? `${wordsOf(restored)} ${restored.length === 1 ? 'is' : 'are'} back from the trash of ${library}` : '',
      back.length ? `${wordsOf(back)} ${back.length === 1 ? 'has its file' : 'have their files'} again` : '',
    ].filter(Boolean).join('. ')
  }
  async function restored(id: string, title: string, embed: string | null, issues: Issue[]): Promise<Ready | null> {
    try {
      const { runs_made } = await post<Told>(inLevel(level, 'library', id, 'restore'), {})
      return { id, title, embed, came: 'restored', runs_made }
    } catch (error) {
      const failure = failureOf(error)
      const is = failure.unsure ? 'was in the trash, and may be restored or not' : 'is in the trash, and could not be restored'
      issues.push({ ...failure, message: `${briefly(title)} ${is}: ${failure.message}` })
      return null
    }
  }
  return { bring, now, stop: () => queue.stop(mine.value) }
}

const wordsOf = (titles: readonly string[]): string => (titles.length === 1 ? briefly(titles[0] ?? '') : counted(titles.length, 'file'))
/** Why a file is not added from here, when it isn't. */
function refusedFor({ name, bytes, said }: Given, most: number): Issue | null {
  const of = briefly(visible(name))
  if (said?.refused) return { ...said.refused, message: said.refused.message.includes(name) ? said.refused.message : `${of}: ${said.refused.message}` }
  if (said?.asks) {
    return {
      code: 'LARGE_FILE',
      message: `${of} is ${humanSize(bytes)}: over ${humanSize(most)}, toft asks before it copies so much`,
      hint: 'Add it on the Library page, which asks, and copy its ![[link]] from there.',
    }
  }
  return said?.title_refused && !said.free ? { ...said.title_refused, message: `${of}: ${said.title_refused.message}` } : null
}
