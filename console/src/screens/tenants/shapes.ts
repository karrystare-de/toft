// What the server says of the tenants, and of a level's own settings, as `screens/tenants.py`
// answers it.

export interface Tenant {
  name: string
  display_name: string | null
  /** For good, archived too: its key is Alt and the number, to nine. Personal is 1. */
  number: number
  /** Personal has its own, which none of these is. */
  colour: string | null
  status: string
  created_at: string
  archived_at: string | null
  personal: boolean
  /** How many promote words it has. Which they are, only its own level says. */
  word_count: number
}
/** What the next new tenant gets. */
export type Coming = Pick<Tenant, 'number'> & { colour: string }
/** What archiving a tenant leaves to go on in it. */
export interface GoesOn {
  running: number
  /** Jobs that have ended, and that no session has collected yet. */
  waiting: number
}
/** What a new tenant is given. */
export type NewNames = Record<'name' | 'display_name', string | null>
/** A tenant after a change: whether it `already` was so, and the run that did it. */
export interface Changed extends Omit<Tenant, 'word_count'> {
  already: boolean
  run_id: string
}
/** A tenant after its colour was changed, or was so already. */
export interface Coloured extends Changed {
  /** The colour it had. */
  was: string
  /** The tenant that had the one it has now, and has the one it `was`. */
  swapped_with: string | null
  changed: boolean
}
/** A level's own settings: never asked of, nor shown in, another level. */
export interface Settings {
  promote_words: string[]
  changed_at: string | null
  /** Counts the changes: a list made from one that was changed since is refused. */
  edit: number
}
/** The word list after a change: how many words, never which. */
export interface WordsChanged {
  word_count: number
  changed: boolean
  edit: number
  /** The run whose change an undo takes back. */
  undo: string | null
}
