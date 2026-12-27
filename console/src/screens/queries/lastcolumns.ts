// The columns of the last result, for a box to offer. They stay when a run after it is refused or cancelled,
// as that is when a name is looked for, and go with a new result.
import { computed, shallowRef, watch } from 'vue'
import type { Column } from '../../editor/names'
import type { Shown } from './rows'

/** What a run says that names a table or a column that is not there. */
export const NO_SUCH = new Set(['NO_SUCH_TABLE', 'NO_SUCH_COLUMN'])
/** Those of what `shown` has, which came `from` a profile, while the box is `on` that: another database has
 * others. */
export function useLastColumns(shown: () => Shown | null, from: () => string | undefined, on: () => string) {
  const last = shallowRef<{ from: string | undefined; columns: Column[] }>({ from: undefined, columns: [] })
  watch([() => shown()?.columns, from], ([columns, its]) => {
    if (columns?.length) last.value = { from: its, columns: columns.map(({ name, type }) => [name, type]) }
  }, { immediate: true })
  return computed(() => (last.value.from === on() ? last.value.columns : []))
}
