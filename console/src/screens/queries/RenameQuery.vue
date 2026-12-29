<script setup lang="ts">
// A query's new name, and the pipelines that ask for it by the one it has. What is wrong with the
// name is said by the server, beside the field.
import { computed } from 'vue'
import { inLevel, post } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useForm } from '../../forms'
import { visible } from '../../text'
import type { Told } from '../../undos'
import { useUses } from '../pipelines/uses'

const props = defineProps<{ level: string; id: string; name: string; live: boolean; /** Says so, and goes on to its new name; `isTypedOn`: with this form. */ done: (name: string, answer: Told, isTypedOn: boolean) => void }>()
const emit = defineEmits<{ cancel: [] }>()
const form = useForm({ level: props.level, form: 'query.rename', of: props.id, name: `another name for ${visible(props.name)}`, begins: () => ({ name: props.name }), typesOn: true, close: () => { emit('cancel') } })
const { now } = form
const { uses, failure: noUses } = useUses(props.level, { query: props.name })
/** Nobody renames it before they could see which pipelines use it, or that this is not known. */
const wait = computed(() => (uses.value || noUses.value ? null : 'Looking for the pipelines that use it'))

function rename(): void {
  const [to, { level, name, done }] = [now.name.trim(), props]
  if (!to || to === name) return
  void form.send(async ({ isHere, goes }) => {
    const answer = await post<Told>(inLevel(level, 'query', name, 'rename'), { to })
    done(to, answer, isHere() && !goes())
    return true
  }, { what: visible(name), done: 'renamed' })
}
</script>

<template>
  <FormBox :title="`Rename ${name}`" @cancel="emit('cancel')">
    <KeptHere :form="form" />
    <p class="muted">Its revisions, tags and links go with it. What asks for it by the old name finds none.<template v-if="live"> The rows on the page go, and their cursor closes.</template></p>
    <p v-if="uses?.said.length" role="alert"><b>{{ visible(uses.said.join(' ')) }}</b> A pipeline that runs it fails until it has the new name.</p>
    <p v-else-if="uses" class="muted">No pipeline runs it.</p>
    <p v-else-if="noUses" role="alert"><b>Whether a pipeline uses it is not known:</b> <SaidWords :text="noUses.message" />.</p>
    <p v-else class="muted">{{ wait }}…</p>
    <label class="stack">The new name<input v-model="now.name" class="line mono" type="text" maxlength="100" autocomplete="one-time-code" form="nowhere" spellcheck="false" :aria-invalid="!!form.refused"></label>
    <ErrorBox v-if="form.refused" :issue="form.refused" />
    <p class="small"><TypedCommand :command="`--tenant ${level} query rename ${name} ${/^[a-z0-9._-]+$/.test(now.name.trim()) ? now.name.trim() : 'NAME'}`" /></p>
    <div class="row end">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="confirm" look="main" :unavailable="(form.going ? 'It is being renamed' : wait) ?? (now.name.trim() && now.name.trim() !== name ? null : 'Type another name')" @press="rename">Rename</KeyButton>
    </div>
  </FormBox>
</template>
