// What is done with a project from its page. Each is an operation's own call, recorded as the same
// one of the command line is.

import type { MENU } from '../../acts'

/** One of the menu: started at once, or with a form of what it takes. */
export interface More extends Started {
  act: keyof typeof MENU
}
export interface Started {
  label: string
  operation: string
  /** What its line in the list of calls says. */
  says: string
  /** The form's title and button, for one that has a form, and its fields that show at once. */
  form?: { does: string; shown: string[]; note?: string }
}
/** The operations that an archived level lets run too. Lint and test are none: each syncs the
 * venv first. */
export const READS = new Set(['storage.outdated', 'storage.open'])
export const MORE: readonly More[] = [
  { label: 'Sync the venv', act: 'syncVenv', operation: 'storage.sync', says: 'Sync' },
  { label: 'Lock again', act: 'lock', operation: 'storage.lock', says: 'Lock' },
  { label: 'Show outdated packages', act: 'outdated', operation: 'storage.outdated', says: 'Outdated packages' },
  { label: 'Add a package…', act: 'addPackage', operation: 'storage.add', says: 'Add a package', form: { does: 'Add', shown: [] } },
  { label: 'Remove a package…', act: 'removePackage', operation: 'storage.remove', says: 'Remove a package', form: { does: 'Remove', shown: [] } },
  { label: 'Upgrade packages…', act: 'upgradePackages', operation: 'storage.upgrade', says: 'Upgrade packages', form: { does: 'Upgrade', shown: ['packages'], note: 'Left empty, every package is upgraded to its newest release that pyproject.toml allows.' } },
  { label: 'Pin the Python version…', act: 'pinPython', operation: 'storage.python_pin', says: 'Pin Python', form: { does: 'Pin', shown: [] } },
  { label: 'Write the context package', act: 'contextPackage', operation: 'storage.context', says: 'Context package' },
  { label: 'Run a uv command…', act: 'uvCommand', operation: 'storage.uv', says: 'uv', form: { does: 'Run', shown: ['args'] } },
]
