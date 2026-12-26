<script setup lang="ts">
// A new document: its title and its kind, whose template is the text it begins with. Ctrl+K opens it with
// a title, for a note.
import { computed, ref, shallowRef, useId } from 'vue'
import { useRouter } from 'vue-router'
import { type Failure, failureOf, inLevel, post } from '../../api'
import { takenTitle } from '../../begins'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { changed } from '../../notices'
import type { Told } from '../../undos'
import { openIn } from '../artifacts/address'
import { unmake } from './changes'
import { madeNow } from './fresh'
import type { Kind } from './shapes'

const props = defineProps<{ level: string; kinds: Kind[]; kind: string }>()
const emit = defineEmits<{ cancel: [] }>()
const router = useRouter()
const [titleId, kindId] = [useId(), useId()]
const TITLE_MAX = 200 // characters, as the server has it
const typed = takenTitle()
const title = ref(typed ?? '')
const kind = ref((typed === null && props.kind) || 'note')
const picked = computed(() => props.kinds.find(({ name }) => name === kind.value))
const sections = computed(() => picked.value?.template.split('\n').filter((line) => line.startsWith('## ')).map((line) => line.slice(3)).join(' · '))
const making = ref(false)
const refused = shallowRef<Failure | null>(null)

async function make(): Promise<void> {
  if (making.value) return
  making.value = true
  refused.value = null
  const { level } = props
  try {
    const made = await post<{ id: string; title: string } & Told>(inLevel(level, 'documents', 'new'), { title: title.value.trim(), kind: kind.value })
    const { id, title: called } = made
    madeNow(id)
    emit('cancel')
    await router.push(openIn(level, { id, type: 'document', kind: kind.value }))
    changed(`Made “${called}” (docs.new).`, unmake(made, level, id))
  } catch (error) {
    refused.value = failureOf(error)
  } finally {
    making.value = false
  }
}
const cannot = computed(() => {
  if (making.value) return 'It is being made'
  const { length } = [...title.value.trim()]
  if (!length) return 'Give it a title first'
  return length > TITLE_MAX ? `A title has at most ${TITLE_MAX} characters, and this one has ${length}: shorten it, and write the rest in the document` : null
})
</script>

<template>
  <FormBox title="New document" @cancel="emit('cancel')">
    <div class="param">
      <div class="param-name"><label :for="titleId"><b>Title</b></label></div>
      <div class="param-value"><input :id="titleId" v-model="title" :maxlength="TITLE_MAX" type="text" autocomplete="one-time-code" form="nowhere"></div>
    </div>
    <div class="param">
      <div class="param-name"><label :for="kindId"><b>Kind</b></label></div>
      <div class="param-value">
        <select :id="kindId" v-model="kind" :aria-describedby="`${kindId}-help`"><option v-for="one in kinds" :key="one.name">{{ one.name }}</option></select>
        <div :id="`${kindId}-help`" class="muted small">{{ picked?.about }} Its template fills the page: {{ sections }}.</div>
      </div>
    </div>
    <ErrorBox v-if="refused" :issue="refused" />
    <div class="row ends">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="cannot" @press="make">Make it</KeyButton>
    </div>
  </FormBox>
</template>
