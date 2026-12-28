// What a colour's name of `colours.css` stands for, for the few that can't take the name itself.

const givenTo = (name: string): string => getComputedStyle(document.documentElement).getPropertyValue(name).trim()

/** Its value in the dark or in the light, as a canvas takes it: what is drawn so has to be told of another look. */
export function valueOf(name: string, isDark: boolean): string {
  // of a name that nobody gave a page would take the colour of its text, and say nothing
  if (import.meta.env.DEV && givenTo('--ink') && !givenTo(name)) throw new Error(`colours.css has no ${name}`)
  const probe = document.body.appendChild(document.createElement('span'))
  // under Windows' contrast themes every element computes the system's colours, but for one that keeps its own
  probe.style.setProperty('forced-color-adjust', 'none')
  probe.style.colorScheme = isDark ? 'dark' : 'light' // `light-dark(...)` goes by the element that asks
  probe.style.color = `var(${name})`
  const { color } = getComputedStyle(probe)
  probe.remove()
  return color
}

/** Its light one, for what stands outside the page, as the tab's icon does: a browser's tabs don't
 * follow toft's look. Of a name with two, `light-dark(#175cf7, #5097ff)`, that is the first. */
export const lightOf = (name: string): string | undefined => /#[0-9a-f]+/i.exec(givenTo(name))?.[0]
