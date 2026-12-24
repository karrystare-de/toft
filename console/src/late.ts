// A part of the page that is loaded when it first shows, so that no other page waits for it. What
// its reader meets until then, or when it can't be loaded, is said in its place.
import { type Component, defineAsyncComponent, defineComponent, h } from 'vue'
import ErrorBox from './components/ErrorBox.vue'

const SOON = 200 // ms, before it is said that it is on its way

/** `what` it is, in words: "the design space". */
export function late(load: () => Promise<Component>, what: string): Component {
  const issue = {
    code: 'PAGE_NOT_LOADED',
    message: `${what} could not be loaded, so it does not show here`,
    hint: 'Reload the page. If the console was stopped, start it again with toft console.',
  }
  const Late = defineAsyncComponent({
    loader: load,
    delay: SOON,
    loadingComponent: { render: () => h('p', { class: 'muted late' }, `Loading ${what}…`) },
    errorComponent: { render: () => h('div', { class: 'late' }, h(ErrorBox, { issue })) },
    onError: (_error, _again, fail) => fail(),
  })
  // the router takes neither `Late` itself nor a function for a page
  return defineComponent({ inheritAttrs: false, setup: (_props, { attrs }) => () => h(Late, attrs) })
}
