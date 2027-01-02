<script setup lang="ts">
// Give a library file the file it is missing. Only the same one is taken: toft compares what is in
// it, and says how large each is when it is another.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { inLevel, post } from '../../api'
import { useRefused } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useDrops } from '../../drops'
import { awayFrom, tell } from '../../notices'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { type Coming, queueOf } from './copying'
import GivePlace from './GivePlace.vue'
import { briefly, type LibraryFile, type Looked } from './shapes'
import TypeSign from './TypeSign.vue'

const props = defineProps<{ level: string; file: LibraryFile }>()
/** `apart`: this other file is to be added as one of its own. */
const emit = defineEmits<{ done: [given: boolean]; apart: [File | string] }>()
const queue = queueOf(props.level)
const title = briefly(props.file.title)
const given = shallowRef<Pick<Coming, 'name' | 'bytes' | 'from'> | null>(null)
const [move, giving, several] = [ref(false), ref(false), ref(false)]
const { refused, refuse } = useRefused(() => props.level)
const box = useTemplateRef('box')

function take(files: readonly File[], folders: readonly string[] = []): void {
  const [file] = files
  several.value = files.length > 1 || (!file && folders.length > 0)
  if (file && !giving.value) put({ name: file.name, bytes: file.size, from: file })
}
function put(one: Pick<Coming, 'name' | 'bytes' | 'from'>): void {
  given.value = one
  refused.value = null
  move.value = false
}
const look = async (path: string): Promise<void> => {
  const { name, bytes, path: from } = await post<Looked>(inLevel(props.level, 'library', 'look'), { path })
  if (!giving.value) put({ name, bytes, from })
}
const { over } = useDrops(() => box.value?.closest('dialog'), () => !giving.value, take)

const now = computed(() => (giving.value && queue.now.value?.file.of === props.file.id ? queue.now.value : null))
const cannot = computed(() => (giving.value ? 'toft compares it' : !given.value ? 'Give the file first' : refused.value?.code === 'LIBRARY_FILE_OTHER' ? 'It is another file' : null))
async function give(): Promise<void> {
  const one = given.value
  if (cannot.value || !one) return
  giving.value = true
  refused.value = null
  // its size is the missing one's, which the form says: nothing more is asked about it
  const [outcome] = await queue.bring([{ ...one, title: props.file.title, move: move.value, confirm: true, of: props.file.id }])
  giving.value = false
  if (outcome?.failure) refuse(outcome.failure, title, 'given its file', `${title} did not get its file`)
  else if (outcome?.added) {
    const hint = outcome.added.moved ? 'What you gave is gone from where it was.' : null
    tell(`${title} has its file again (docs.library_put_back).`, { hint, on: awayFrom(props.level, 'a file that was missing is there again.', hint) })
    emit('done', true)
  }
}
function leave(): void {
  now.value?.stop?.()
  emit('done', false)
}
</script>

<template>
  <FormBox :title="`Give ${visible(title)} its file again`" class="adding" @cancel="leave">
    <div ref="box" class="stack" :class="{ 'is-over': over }">
      <p class="muted">The same file as it was: {{ visible(file.name) }}, {{ file.size }}. toft compares what is in it.</p>
      <GivePlace :level="level" :of="`library.mend ${file.id}`" one :look="look" @take="take" />
      <p v-if="several" class="small waits" role="alert">It is one file: give that one alone.</p>
      <div v-if="given" class="to-add">
        <div class="row">
          <TypeSign :name="given.name" />
          <b class="grow">{{ visible(given.name) }}</b>
          <select v-if="typeof given.from === 'string'" v-model="move" :aria-label="`Copy or move ${visible(given.name)}`" :disabled="giving">
            <option :value="false">Copy it</option><option :value="true">Move it</option>
          </select>
          <span class="muted">{{ humanSize(given.bytes) }}</span>
        </div>
        <p v-if="move" class="small waits">It goes from there once its copy is whole. No Undo brings it back.</p>
        <progress v-if="now" :value="now.gone" :max="given.bytes || 1" :aria-label="`${humanSize(now.gone)} of ${humanSize(given.bytes)}`" />
      </div>
      <ErrorBox v-if="refused" :issue="refused">
        <KeyButton v-if="refused.code === 'LIBRARY_FILE_OTHER' && given" alike small @press="emit('apart', given.from)">Add it as a file of its own</KeyButton>
      </ErrorBox>
    </div>
    <div class="row ends">
      <span class="grow muted" role="status">{{ giving ? 'Comparing what is in it…' : '' }}</span>
      <KeyButton act="cancel" @press="leave">Cancel</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="cannot" @press="give">Give it this file</KeyButton>
    </div>
  </FormBox>
</template>
