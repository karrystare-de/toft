// Files that are dragged over the page. A place that takes them says so while they are over it
// (`useDrops`); anywhere else a drop does nothing: the browser would leave the console and open the
// file in its place (`guardDrops`).
import { onBeforeUnmount, onMounted, ref } from 'vue'

export const bringsFiles = (data: DataTransfer | null): boolean => !!data?.types.includes('Files')

/** Keep a drop that no place took from replacing the page, for as long as that is open. */
export function guardDrops(): void {
  const refuse = (event: DragEvent) => {
    if (event.defaultPrevented || !bringsFiles(event.dataTransfer)) return
    event.preventDefault()
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'none'
  }
  onMounted(() => { for (const what of ['dragover', 'drop'] as const) window.addEventListener(what, refuse) })
  onBeforeUnmount(() => { for (const what of ['dragover', 'drop'] as const) window.removeEventListener(what, refuse) })
}

/** The files of a drop or a paste, and the folders among them, which a page can't read. */
export function filesOf(data: DataTransfer | null): { files: File[]; folders: string[] } {
  const files: File[] = []
  const folders: string[] = []
  for (const one of data?.items ?? []) {
    if (one.kind !== 'file') continue
    const entry = one.webkitGetAsEntry?.()
    const file = one.getAsFile()
    if (entry?.isDirectory) folders.push(entry.name)
    else if (file) files.push(file)
  }
  return { files, folders }
}

/** Take files that are dropped anywhere on `box`, while the component is on the page: `over` says
 * whether some are over it now. `can` is asked as they are dropped. */
export function useDrops(box: () => HTMLElement | null | undefined, can: () => boolean, dropped: (files: File[], folders: string[]) => void) {
  const over = ref(false)
  function above(event: DragEvent): void {
    if (event.defaultPrevented || !bringsFiles(event.dataTransfer)) return // a place in it has them
    event.preventDefault()
    if (event.dataTransfer) event.dataTransfer.dropEffect = can() ? 'copy' : 'none'
    over.value = true
  }
  function leave(event: DragEvent): void {
    if (!(event.relatedTarget instanceof Node) || !box()?.contains(event.relatedTarget)) over.value = false
  }
  function drop(event: DragEvent): void {
    over.value = false
    if (event.defaultPrevented || !bringsFiles(event.dataTransfer)) return
    event.preventDefault()
    const { files, folders } = filesOf(event.dataTransfer)
    if (can() && (files.length || folders.length)) dropped(files, folders)
  }
  let at: HTMLElement | null | undefined
  onMounted(() => {
    at = box()
    at?.addEventListener('dragover', above)
    at?.addEventListener('dragleave', leave)
    at?.addEventListener('drop', drop)
  })
  onBeforeUnmount(() => {
    at?.removeEventListener('dragover', above)
    at?.removeEventListener('dragleave', leave)
    at?.removeEventListener('drop', drop)
  })
  return { over }
}
