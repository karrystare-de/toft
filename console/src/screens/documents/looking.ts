// What the page says of the thing that a `[[link]]` leads to, before it is opened (`editor/peek.ts`): the
// first lines of a document, or of the section that is named, the SQL of a query, the columns of a table,
// how a task stands.
import { failureOf, inLevel, post } from '../../api'
import { near } from '../../days'
import type { Look, Peeks } from '../../editor/peek'
import { inWords } from '../../text'
import { midnight } from '../../time'
import { goneIs, type Preview } from './shapes'

const CODE = ['query', 'lake_table']
const PRESET = /^!\[\[\s*preset:/i // which no thing of the level is

/** Of the document `id` of `level`, whose text has the link. */
export const lookingFor = (level: string, id: string): Peeks['look'] => async (link, signal) => {
  if (PRESET.test(link)) return null
  try {
    return lookOf(link, await post<Preview>(inLevel(level, 'documents', id, 'preview'), { target: link }, { signal }), midnight())
  } catch (error) {
    return { title: said(link), about: '', text: '', code: false, note: `It could not be asked for: ${failureOf(error).message}.` }
  }
}
/** What a link says, without its brackets. */
const said = (link: string): string => link.replace(/^!\[\[|\]\]$/g, '')

export function lookOf(link: string, { names, text, more, section, facts, problem }: Preview, today: string): Look {
  if (!names) {
    const note = `${link.startsWith('!') ? 'The library has no file of that name.' : 'Nothing has that name here.'} The Links panel lists it.`
    return { title: said(link), about: '', text: '', code: false, note, nowhere: true }
  }
  const { type, kind, status, heading } = names
  const waits = facts.status === 'waiting'
  const about = [
    kind ?? type, status === 'active' ? '' : status, facts.engine ?? '', facts.status ?? '', facts.priority ? `${facts.priority} priority` : '',
  ].filter(Boolean).map(inWords)
  if (facts.due) about.push(`${waits ? 'to chase' : 'due'} ${near(facts.due, today)}`)
  if (waits && facts.waiting_for) about.push(`for ${facts.waiting_for}`)
  if (names.id.startsWith('personal:')) about.push('Personal')
  const notes = [
    names.gone ? `It ${goneIs(type)}.` : '',
    section === false ? `It has no section “${heading ?? ''}” any more: this is how it begins.` : '',
    problem ? `The rest of it can’t be read: ${problem.message}.` : '',
    type === 'document' && !text && !problem ? (section ? 'That section has no text yet.' : 'It has no text yet.') : '',
  ]
  return {
    title: names.name.replace(/^personal:/, '') + (section ? ` › ${heading ?? ''}` : ''), about: about.join(' · '),
    text: more && !text.endsWith('…') ? `${text}\n…` : text, code: CODE.includes(type), note: notes.filter(Boolean).join(' '),
  }
}
