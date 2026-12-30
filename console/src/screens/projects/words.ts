// How the pages of the projects say what they show.
import { many, number } from '../../text'
import { timed } from '../../time'
import type { Call } from '../calls/calls'
import type { Git, GitLine, Place, Went } from './shapes'

/** What the template does for a kind, as the form of a new project says it. */
export const KINDS: Record<string, string> = {
  library: 'A library is ready to build and to version; its CHANGELOG is used from the first release.',
  component: 'A component is a part for other projects: Build makes its wheel.',
  prototype: 'A prototype gets a first notebook.',
  experiment: 'An experiment gets a first notebook.',
  benchmark: 'A benchmark gets a benchmarks/ folder and a bench task.',
  script: 'A script gets a command of its own for its package.',
}
export const MADE_WITH = 'Every project gets src/, tests/ with one passing test, notebooks/, inputs/, outputs/, .vscode/ and the agent files, then git init with one first commit.'

/** What becomes of a folder that is at a new project's place already; '' when nothing is there. */
export function placeOf({ scope, there, holds, git }: Place): string {
  if (!there || !holds) return ''
  return `The folder ${scope} is there already, with ${holds === 1 ? 'one file or folder' : `${number(holds)} files and folders`} in it. It becomes the project’s: toft adds what it lacks of the template, and changes nothing that is there.${git ? ' It is a git repository, so toft makes no commit in it.' : ''}`
}

/** `passed`, `failed`: how the last lint or test went. */
export const wentOf = (went: Went): string => (went.passed ? 'passed' : 'failed')
/** `main · 3 changed`, `main · clean`, `no branch · a merge goes on`; of one with a submodule that
 * git was not asked to look into, that. */
export function gitOf({ branch, doing, changed, unseen }: Pick<GitLine | Git, 'branch' | 'doing' | 'changed' | 'unseen'>): string {
  const how = changed ? `${number(changed)} changed` : unseen || doing || changed === null ? '' : 'clean'
  return [branch ?? 'no branch', doing && `a ${doing} goes on`, how, unseen && 'a submodule not looked into'].filter(Boolean).join(' · ')
}
export const outdatedOf = (packages: readonly unknown[]): string => (packages.length ? `${number(packages.length)} outdated` : 'none outdated')
/** `2 outdated, asked today 09:58`, for `TimedWords`. */
export const askedOf = (outdated: { asked_at: string; packages: readonly unknown[] }): string => `${outdatedOf(outdated.packages)}, asked ${timed(outdated.asked_at)}`

/** The words that are typed for a command, as a shell takes them: quotes keep a space in a word.
 * Null when a quote is not closed. */
export function wordsOf(text: string): string[] | null {
  const words: string[] = []
  let [word, quote] = ['', '']
  let within = false // a word, though it may be empty: ''
  for (const letter of text) {
    if (quote) {
      if (letter === quote) quote = ''
      else word += letter
    } else if (letter === '"' || letter === "'") [quote, within] = [letter, true]
    else if (/\s/.test(letter)) {
      if (within) words.push(word);
      [word, within] = ['', false]
    } else [word, within] = [word + letter, true]
  }
  if (quote) return null
  return within ? [...words, word] : words
}

/** What a call that ended well did, where its log does not say it. */
export function toldOf({ operation, ended }: Call): string {
  const report = ended?.report ?? {}
  if (operation === 'storage.open') return 'VS Code has it.'
  if (operation === 'storage.approve_secrets') return `${ended?.warnings.length ? 'A run gets each once its profile is there' : 'A run gets them from now on'}: approve again after a change of what it asks for.`
  if (operation === 'storage.outdated' && Array.isArray(report.packages)) return `${many(report.packages.length, 'package')} with a newer release.`
  if (operation === 'storage.project_update' && Array.isArray(report.added)) {
    const buttons = Array.isArray(report.buttons) ? report.buttons.length : 0
    return `${many(report.added.length, 'part')} added${buttons ? `, and its name set in ${many(buttons, 'button')} of VS Code` : ''}. Look at git’s changes before you commit them.`
  }
  if (operation === 'storage.context') return `${many(Number(report.documents ?? 0), 'document')} and ${many(Number(report.tasks ?? 0), 'open task')} are in ${report.folder}, for the coding agents that work in it.`
  if (operation === 'storage.project_reset' && Array.isArray(report.removed)) {
    const caches = report.removed.filter((one) => one !== '.venv').length
    return `Its venv was made again${caches ? `, and ${many(caches, 'cache')} removed` : ''}.`
  }
  return ''
}
