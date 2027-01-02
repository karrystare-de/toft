// What registers a key while a page is there, and from which file; and which act a press would do,
// without doing it. A test that wants it mocks `src/keys` with `watching`.
import { getCurrentInstance, onBeforeUnmount, onMounted } from 'vue'
import { type Act, ACTS } from '../src/acts'
import type * as Forms from '../src/forms'
import type * as Keys from '../src/keys'

export interface Registered { file: string; act: Act; can: () => boolean; button?: () => Element | null | undefined; does?: () => string }
/** Those that are there now. */
export const live = new Set<Registered>()
/** Every one that was there: `file act`. */
export const seen = new Set<string>()
/** The parts of a page that take keys themselves, and are there now. */
export const parts = new Set<Keys.PartKeys & { file: string }>()
/** While this is a list, a press does nothing: what it would do goes in here. */
export const instead: { of: Act[] | null } = { of: null }

type Me = { type: { __file?: string }; props: { inRow?: Act }; vnode: { ctx?: Me } }
const fileOf = (me: Me | undefined) => (me?.type.__file ?? '').replace(/^.*\/src\//, '')

export function watching(real: typeof Keys): typeof Keys {
  const useKey: typeof Keys.useKey = (act, run, told) => {
    const me = getCurrentInstance() as unknown as Me
    // a button is of the page whose template has it
    const file = fileOf(/(KeyButton|ChoiceRow|CheckRow)\.vue$/.test(me.type.__file ?? '') ? me.vnode.ctx : me)
    const { inRow } = me.props // a button of a row was there with its key: its list has that, or the page has one for several lists
    if (inRow) {
      onMounted(() => { if ([...live].some(({ act: one }) => one === inRow)) seen.add(`${file} ${inRow}`) })
      // or its list takes the key itself, while the focus is on a row
      const walked = () => { if ([...parts].some(({ lines }) => lines().some(([, keys]) => keys === ACTS[inRow]))) seen.add(`${file} ${inRow}`) }
      document.addEventListener('focusin', walked)
      onBeforeUnmount(() => document.removeEventListener('focusin', walked))
    }
    let now: Registered | undefined
    const forget = () => { if (now) live.delete(now) }
    real.useKey(() => {
      forget()
      const named = act()
      now = named && { file, act: named, can: told.enabled ?? (() => true), button: told.button, does: told.does }
      if (now) live.add(now)
      if (named) seen.add(`${file} ${named}`)
      return named
    }, () => {
      if (instead.of && now) instead.of.push(now.act)
      else run()
    }, told)
    onBeforeUnmount(forget)
  }
  return {
    ...real, useKey,
    useFilterKey: (box, when = () => true) => {
      real.useFilterKey(box, () => false) // the rows know it; its key is this one's
      useKey(() => (when() ? 'filter' : undefined), () => box()?.focus(), { does: () => 'To the filter', enabled: () => !!box() })
    },
    usePartKeys: (part) => {
      const one = { ...part, file: fileOf(getCurrentInstance() as unknown as Me) }
      real.usePartKeys(part)
      parts.add(one)
      onBeforeUnmount(() => parts.delete(one))
    },
  }
}

/** The small forms that are there now: where each keeps what is typed in it, and what it is made of. */
export const forms = new Set<{ file: string; address: string; at: () => Element | null }>()
export function watchingForms(real: typeof Forms): typeof Forms {
  return {
    ...real,
    useForm: (told) => {
      const me = getCurrentInstance() as unknown as Me & { proxy: { $el: Node } | null }
      const one = { file: fileOf(me), address: real.addressOf(told), at: () => { const its = me.proxy?.$el; return its instanceof Element ? its : its?.parentElement ?? null } }
      onMounted(() => forms.add(one))
      onBeforeUnmount(() => forms.delete(one))
      return real.useForm(told)
    },
  }
}
