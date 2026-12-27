// "Use here" on a template of personal's: the tenant gets its own copy under the same name, as a
// template's name says which documents start from it, so there is nothing to ask first.
import { useChanges } from '../../changes'
import { labelOf, notActive } from '../../levels'
import { visible } from '../../text'
import type { Copied } from '../use/shapes'
import { bare, type Here } from './shapes'

export function useCopying(level: () => string, then: () => Promise<unknown>) {
  const { changeOf, makingOf } = useChanges(level, then)
  return {
    makingOf,
    /** Why no copy of it can be taken now. */
    cannot: (here: Here): string | null => notActive(level())
      ?? (here ? `${visible(labelOf(level()))} has its own already: go back to the built-in one on its page first` : null),
    use: (id: string, name: string): Promise<boolean> => {
      const into = visible(labelOf(level()))
      return changeOf<Copied>(id, ['use'], { of: id }, `Copied Personal’s ${bare(name)} template into ${into} (tenant.use_here). New ones in ${into} start from the copy.`)
    },
  }
}
