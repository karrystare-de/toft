<script setup lang="ts">
// A new document: its title and its kind, whose template is the text it begins with.
import { computed, useId } from 'vue'
import { useRouter } from 'vue-router'
import { inLevel, post } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import { type Sent, useForm } from '../../forms'
import { changed } from '../../notices'
import { visible } from '../../text'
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
const form = useForm({
  level: props.level, form: 'docs.new', name: 'a new document', begins: () => ({ title: '', kind: props.kind || 'note', initiative: '' }), close: () => { emit('cancel') },
})
const { now } = form
const picked = computed(() => props.kinds.find(({ name }) => name === now.kind))
const sections = computed(() => picked.value?.template.split('\n').filter((line) => line.startsWith('## ')).map((line) => line.slice(3)).join(' · '))
const initiatives = useTaking(() => props.level)

/** Its page opens for who waited for it at the form; else the notice has the way there. */
async function make(): Promise<void> {
  const [{ level }, { kind }, title] = [props, now, now.title.trim()]
  const into = initiatives.value.find(({ id }) => id === now.initiative)
  let say: (isOpen: boolean) => void = () => undefined
  let page = ''
  const isWaited = await form.send(async ({ isHere }: Sent) => {
    const made = await post<{ id: string; title: string } & Told>(inLevel(level, 'documents', 'new'), { title, kind, ...(into ? { initiative: into.id } : {}) })
    const { id, title: called } = made
    madeNow(id)
    page = openIn(level, { id, type: 'document', kind })
    say = (isOpen) => {
      changed(`Made “${called}”${into ? `, in “${into.name}”` : ''} (docs.new).`, unmake(made, level, id), isOpen ? {} : { act: { label: 'Open it', run: () => router.push(page) } })
    }
    if (!isHere()) say(false)
    return true
  }, { what: `“${visible(title)}”`, done: 'made' })
  if (isWaited) {
    await router.push(page)
    say(true)
  }
}
const cannot = computed(() => (form.going ? 'It is being made' : now.title.trim() ? null : 'Give it a title first'))
</script>

<template>
  <FormBox title="New document" @cancel="emit('cancel')">
    <KeptHere :form="form" />
    <div class="param">
      <div class="param-name"><label :for="titleId"><b>Title</b></label></div>
      <div class="param-value"><input :id="titleId" v-model="now.title" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere"></div>
    </div>
    <div class="param">
      <div class="param-name"><label :for="kindId"><b>Kind</b></label></div>
      <div class="param-value">
        <select :id="kindId" v-model="now.kind" :aria-describedby="`${kindId}-help`"><option v-for="one in kinds" :key="one.name">{{ one.name }}</option></select>
        <div :id="`${kindId}-help`" class="muted small">{{ picked?.about }} Its template fills the page: {{ sections }}.</div>
      </div>
    </div>
    <div v-if="initiatives.length" class="param">
      <div class="param-name"><label :for="initiativeId"><b>Initiative</b></label> <span class="muted small">optional</span></div>
      <div class="param-value">
        <select :id="initiativeId" v-model="now.initiative" aria-label="Initiative">
          <option value="">None</option>
          <option v-for="one in initiatives" :key="one.id" :value="one.id">{{ saidOf(one, false) }}</option>
        </select>
      </div>
    </div>
    <ErrorBox v-if="form.refused" :issue="form.refused" />
    <div class="row ends">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="cannot" @press="make">Make it</KeyButton>
    </div>
  </FormBox>
</template>
