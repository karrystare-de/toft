<script setup lang="ts">
// A new document: its title and its kind, whose template is the text it begins with.
import { computed, ref, shallowRef, useId } from 'vue'
import { useRouter } from 'vue-router'
import { type Failure, failureOf, inLevel, post } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { changed } from '../../notices'
import type { Told } from '../../undos'
import { openIn } from '../artifacts/address'
import { saidOf, useTaking } from '../designs/initiatives'
import { unmake } from './changes'
import { madeNow } from './fresh'
import type { Kind } from './shapes'

const props = defineProps<{ level: string; kinds: Kind[]; kind: string }>()
const emit = defineEmits<{ cancel: [] }>()
const router = useRouter()
const [titleId, kindId, initiativeId] = [useId(), useId(), useId()]
const title = ref('')
const kind = ref(props.kind || 'note')
const picked = computed(() => props.kinds.find(({ name }) => name === kind.value))
const sections = computed(() => picked.value?.template.split('\n').filter((line) => line.startsWith('## ')).map((line) => line.slice(3)).join(' · '))
const initiatives = useTaking(() => props.level)
const initiative = ref('')
const making = ref(false)
const refused = shallowRef<Failure | null>(null)

async function make(): Promise<void> {
  if (making.value) return
  making.value = true
  refused.value = null
  const { level } = props
  const into = initiatives.value.find(({ id }) => id === initiative.value)
  try {
    const made = await post<{ id: string; title: string } & Told>(inLevel(level, 'documents', 'new'), { title: title.value.trim(), kind: kind.value, ...(into ? { initiative: into.id } : {}) })
    const { id, title: called } = made
    madeNow(id)
    emit('cancel')
    await router.push(openIn(level, { id, type: 'document', kind: kind.value }))
    changed(`Made “${called}”${into ? `, in “${into.name}”` : ''} (docs.new).`, unmake(made, level, id))
  } catch (error) {
    refused.value = failureOf(error)
  } finally {
    making.value = false
  }
}
const cannot = computed(() => (making.value ? 'It is being made' : title.value.trim() ? null : 'Give it a title first'))
</script>

<template>
  <FormBox title="New document" @cancel="emit('cancel')">
    <div class="param">
      <div class="param-name"><label :for="titleId"><b>Title</b></label></div>
      <div class="param-value"><input :id="titleId" v-model="title" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere"></div>
    </div>
    <div class="param">
      <div class="param-name"><label :for="kindId"><b>Kind</b></label></div>
      <div class="param-value">
        <select :id="kindId" v-model="kind" :aria-describedby="`${kindId}-help`"><option v-for="one in kinds" :key="one.name">{{ one.name }}</option></select>
        <div :id="`${kindId}-help`" class="muted small">{{ picked?.about }} Its template fills the page: {{ sections }}.</div>
      </div>
    </div>
    <div v-if="initiatives.length" class="param">
      <div class="param-name"><label :for="initiativeId"><b>Initiative</b></label> <span class="muted small">optional</span></div>
      <div class="param-value">
        <select :id="initiativeId" v-model="initiative" aria-label="Initiative">
          <option value="">None</option>
          <option v-for="one in initiatives" :key="one.id" :value="one.id">{{ saidOf(one, false) }}</option>
        </select>
      </div>
    </div>
    <ErrorBox v-if="refused" :issue="refused" />
    <div class="row ends">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="cannot" @press="make">Make it</KeyButton>
    </div>
  </FormBox>
</template>
