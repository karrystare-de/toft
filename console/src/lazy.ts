// A page that is loaded when it is first opened, so that the console's own file stays small: it says
// that it is on its way when that takes a moment, and what to do when it can't be had.
import { type Component, defineAsyncComponent, type FunctionalComponent, h } from 'vue'
import ErrorBox from './components/ErrorBox.vue'

const Waiting: FunctionalComponent = () => h('section', { class: 'page' }, h('p', { class: 'muted', role: 'status' }, 'Opening the page…'))
const NotLoaded: FunctionalComponent = () => h('section', { class: 'page' }, h(ErrorBox, {
  issue: {
    code: 'PAGE_NOT_LOADED',
    message: 'this page could not be loaded',
    hint: 'Reload the page. If the console was stopped, start it again with toft console.',
  },
}))

/** The component that `load` gives, as a view of a route: the router would warn of an async one. */
export function lazily(load: () => Promise<Component>): Component {
  const Loaded = defineAsyncComponent({ loader: () => load().catch(() => NotLoaded), loadingComponent: Waiting })
  const View: FunctionalComponent = (_, { attrs }) => h(Loaded, attrs)
  View.displayName = 'LazyPage' // by which the router knows it from a function that loads one
  return View
}
