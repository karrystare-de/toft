<script setup lang="ts">
// A page of the library takes files wherever they are dropped on it: they open the form that adds
// them, filled in already.
import { nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { useDrops } from '../../drops'
import { labelOf, notActive } from '../../levels'
import { visible } from '../../text'
import AddForm from './AddForm.vue'

const props = defineProps<{ level: string }>()
const emit = defineEmits<{ begun: [] }>()
const place = useTemplateRef('place')
const form = useTemplateRef('form')
const given = shallowRef<{ files: File[]; folders: string[]; path?: string } | null>(null)
const opened = ref(0)
function open(files: File[] = [], folders: string[] = [], path?: string): void {
  if (given.value) return form.value?.take(files, folders)
  opened.value += 1
  given.value = { files, folders, path }
}
const why = () => notActive(props.level)
const { over } = useDrops(() => place.value?.closest<HTMLElement>('main, .beside-page'), () => !why(), open)
async function begun(): Promise<void> {
  given.value = null
  await nextTick()
  emit('begun')
}
/** `one`: a file that is in the form as it opens, or the path of one. */
defineExpose({ open: (one?: File | string) => (typeof one === 'string' ? open([], [], one) : open(one ? [one] : [])) })
</script>

<template>
  <span ref="place" hidden />
  <div v-if="over && !given" class="drop-over">
    <div role="status">
      <b>{{ why() ? 'Nothing can be added here' : `Drop to add to ${visible(labelOf(level))}’s library` }}</b>
      <span>{{ why() ?? 'They are copied; the originals stay where they are. You can give titles, a source and tags before anything is added.' }}</span>
      <span class="muted">Let go outside the window to leave it.</span>
    </div>
  </div>
  <AddForm v-if="given" :key="opened" ref="form" :level="level" :files="given.files" :folders="given.folders" :path="given.path" @begun="begun" @done="given = null" />
</template>
