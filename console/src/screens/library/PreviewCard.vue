<script setup lang="ts">
// What is in a file, as far as the browser shows it: a PDF in its own viewer, a picture, the start
// of a text. Nothing in the file runs in the page.
import { computed, onBeforeUnmount, onMounted, ref, useTemplateRef } from 'vue'
import { inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { useProven } from '../../proven'
import { visible } from '../../text'
import PdfView from './PdfView.vue'
import type { LibraryFile } from './shapes'
import TextView from './TextView.vue'
import TypeSign from './TypeSign.vue'

const props = defineProps<{ level: string; file: LibraryFile }>()
const emit = defineEmits<{ download: []; picture: [size: string] }>()
/** Whether it has the whole width, with the details under it. */
const wide = defineModel<boolean>('wide', { required: true })

const frameAt = computed(() => `/pdf/${encodeURIComponent(props.level)}/${encodeURIComponent(props.file.id)}`)
// a browser that says nothing of a viewer has one
const viewer = navigator.pdfViewerEnabled !== false
const pdf = useTemplateRef('pdf')
/** Whether the keys go to the viewer now: the page has none of them then. */
const inside = ref(false)
const look = () => { inside.value = document.activeElement?.tagName === 'IFRAME' }
// the page is told that the focus left it, and nothing of where in the frame it is
const looks = [['focusin', document], ['blur', window], ['focus', window]] as const
onMounted(() => { for (const [what, on] of looks) on.addEventListener(what, look) })
onBeforeUnmount(() => { for (const [what, on] of looks) on.removeEventListener(what, look) })

const { at: picture, came } = useProven(() => (props.file.kind === 'image' ? inLevel(props.level, 'library', props.file.id, 'file') : null))
const size = ref('')
const broken = ref(false)
const real = ref(false)
function drawn(event: Event): void {
  const { naturalWidth: across, naturalHeight: down } = event.target as HTMLImageElement
  size.value = across ? `${across.toLocaleString('en-US')} × ${down.toLocaleString('en-US')} pixels` : ''
  emit('picture', size.value)
  void came()
}
const failed = async () => { broken.value = await came() } // else it comes once the console is back
const lines = ref('')
const kind = computed(() => (props.file.kind === 'image' && broken.value ? 'other' : props.file.kind))
const words = computed(() => (broken.value
  ? 'The browser can’t draw this picture. A document that shows it has its name, type and size instead, and opens this page.'
  : `There is no preview for ${/^[aeiou]/i.test(props.file.type) ? 'an' : 'a'} ${visible(props.file.type)}. A document that shows it has its name, type and size instead, and opens this page.`))
</script>

<template>
  <section class="card preview" aria-label="Preview">
    <div v-if="kind !== 'other'" class="row preview-bar">
      <template v-if="kind === 'pdf' && viewer">
        <span>In the browser’s own viewer</span>
        <KeyButton act="intoPreview" small @press="pdf?.focus()">Go into it</KeyButton>
        <span class="muted" role="status">{{ inside ? 'The keys are the viewer’s now. Tab goes through its buttons and back to the page; a click outside it does so at once.' : '' }}</span>
      </template>
      <template v-else-if="kind === 'image'">
        <span v-if="size">{{ size }}</span>
        <KeyButton act="intoPreview" small @press="real = !real">{{ real ? 'Fit it in' : 'Real size' }}</KeyButton>
      </template>
      <span v-else-if="kind === 'text'" role="status">{{ lines }}</span>
      <span class="grow" />
      <KeyButton act="wide" small @press="wide = !wide">{{ wide ? 'Beside its details' : 'Wider' }}</KeyButton>
    </div>
    <template v-if="kind === 'pdf' && viewer">
      <PdfView ref="pdf" :address="`${frameAt}#view=FitH`" :name="`${visible(file.name)}, in the browser’s viewer`" />
      <p class="muted small preview-note">A link in a PDF leaves the console, and the browser asks first. Ctrl+click opens it in a tab of its own.</p>
    </template>
    <div v-else-if="kind === 'pdf'" class="no-preview">
      <TypeSign :name="file.name" :kind="file.kind" large />
      <b>{{ visible(file.name) }}</b>
      <span>This browser shows no PDF inside a page: it has no viewer for them, or it is set to download them.</span>
      <div class="row">
        <KeyButton alike @press="emit('download')">Download it</KeyButton>
        <a class="button" :href="frameAt" target="_blank" rel="noopener noreferrer">Open in a tab</a>
      </div>
    </div>
    <div v-else-if="kind === 'image'" class="picture" :class="{ real }" tabindex="0" role="group" aria-label="The picture">
      <img v-if="picture" :src="picture" :alt="visible(file.title)" @load="drawn" @error="failed">
    </div>
    <TextView v-else-if="kind === 'text'" :id="file.id" :level="level" @said="lines = $event" />
    <div v-else class="no-preview">
      <TypeSign :name="file.name" :kind="file.kind" large />
      <b>{{ visible(file.name) }}</b>
      <span class="muted">{{ visible(file.type) }} · {{ file.size }}</span>
      <span>{{ words }}</span>
      <KeyButton alike @press="emit('download')">Download it</KeyButton>
    </div>
  </section>
</template>
