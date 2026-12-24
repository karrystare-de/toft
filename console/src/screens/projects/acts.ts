// What is done with a project from its page. Each is an operation's own call, recorded as the same
// one of the command line is.

/** One of the menu: started at once, or with a form of what it takes. */
export interface More {
  label: string
  keys: string
  operation: string
  /** What its line in the list of calls says. */
  says: string
  /** The form's title and button, for one that has a form, and its fields that show at once. */
  form?: { act: string; shown: string[]; note?: string }
}
/** The operations that change nothing: an archived level lets them run too. */
export const READS = new Set(['storage.lint', 'storage.test', 'storage.outdated', 'storage.open'])
export const MORE: readonly More[] = [
  { label: 'Sync the venv', keys: 'S', operation: 'storage.sync', says: 'Sync' },
  { label: 'Lock again', keys: 'L', operation: 'storage.lock', says: 'Lock' },
  { label: 'Show outdated packages', keys: 'O', operation: 'storage.outdated', says: 'Outdated packages' },
  { label: 'Add a package…', keys: 'A', operation: 'storage.add', says: 'Add a package', form: { act: 'Add', shown: [] } },
  { label: 'Remove a package…', keys: 'R', operation: 'storage.remove', says: 'Remove a package', form: { act: 'Remove', shown: [] } },
  { label: 'Upgrade packages…', keys: 'U', operation: 'storage.upgrade', says: 'Upgrade packages', form: { act: 'Upgrade', shown: ['packages'], note: 'Left empty, every package is upgraded to its newest release that pyproject.toml allows.' } },
  { label: 'Pin the Python version…', keys: 'P', operation: 'storage.python_pin', says: 'Pin Python', form: { act: 'Pin', shown: [] } },
  { label: 'Run a uv command…', keys: 'V', operation: 'storage.uv', says: 'uv', form: { act: 'Run', shown: ['args'] } },
  { label: 'Run a git command…', keys: 'G', operation: 'storage.git', says: 'git', form: { act: 'Run', shown: ['args'] } },
  { label: 'Run any command…', keys: 'C', operation: 'storage.command', says: 'Command', form: { act: 'Run', shown: ['args'] } },
]
