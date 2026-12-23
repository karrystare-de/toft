// How screen 31 calls things.
import type { Verdict } from './work'

export const counted = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`

export const TYPES: Record<string, string> = {
  document: 'Documents', query: 'Queries', pipeline: 'Pipelines', preset: 'Presets', project: 'Projects',
}
export const typeOf = ({ type, kind }: { type: string | null; kind?: string | null }): string =>
  type === 'document' && kind ? `document · ${kind}` : type ?? 'gone since'
/** Whether its name is a text; any other's is what a command takes. */
export const isTitle = (type: string | null): boolean => type === 'document'

/** What a finding is, and what may stand in its place, to show how such a thing looks. */
const KINDS: Record<string, { label: string; instead: string }> = {
  credential: { label: 'credential', instead: '<from the vault>' },
  email: { label: 'email address', instead: 'the team' },
  ip: { label: 'IP address', instead: 'the server' },
  host: { label: 'hostname', instead: 'db.example' },
  word: { label: 'word on the list', instead: 'another word' },
  tenant: { label: 'the tenant’s name', instead: 'another word' },
}
export const kindOf = (kind: string) => KINDS[kind] ?? { label: kind, instead: 'another word' }

/** The verdict on a dry run: a word, what is so, and what to do now. */
export function saidOf({ is, going, about, findings }: Verdict, level: string): { word: string; head: string; text: string } {
  switch (is) {
    case 'out':
      return { word: 'nothing left', head: 'Everything is left out.', text: 'Take one along again, or pick others.' }
    case 'stale':
      return {
        word: 'scan again', head: `${counted(about, 'copy', 'copies')} changed since the last scan.`,
        text: 'Scan again to see what is left. Nothing can be copied until then.',
      }
    case 'findings': {
      const who = about < going ? `${about} of ${going} ${about === 1 ? 'says' : 'say'}` : going === 1 ? 'It says' : `All ${going} say`
      return {
        word: `${counted(findings, 'finding')} open`, head: `${who} something that is ${level}’s.`,
        text: 'You can confirm once no finding is open: change the copy, or leave the thing out.',
      }
    }
    case 'problem':
      return {
        word: `${about} can’t be copied`, head: about === 1 ? 'One can’t be copied as it is.' : `${about} can’t be copied as they are.`,
        text: 'You can confirm once that is put right, or the thing is left out.',
      }
    case 'name':
      return {
        word: `${counted(about, 'name')} to change`,
        head: about === 1 ? 'One copy can’t have the name it has.' : `${about} copies can’t have the names they have.`,
        text: 'You can confirm once each has a name that is free in Personal.',
      }
    default:
      return {
        word: 'no finding open', head: `${counted(going, 'thing')} can be copied to Personal.`,
        text: `The scan knows ${level}’s words, credentials, email addresses, IP addresses and hostnames. It can’t know a person’s name, or a figure that gives ${level} away: read each copy once.`,
      }
  }
}
/** What a scan that was made again found, in a notice. */
export function foundAgain({ is, findings, about }: Verdict): string {
  if (is === 'findings') return `Scanned again: ${counted(findings, 'finding')} still open`
  if (is === 'name') return `Scanned again: ${counted(about, 'name')} to change`
  if (is === 'problem') return `Scanned again: ${about} can’t be copied as ${about === 1 ? 'it is' : 'they are'}`
  return is === 'stale' ? 'Scanned again, and changed since' : 'Scanned again: no finding is open'
}
