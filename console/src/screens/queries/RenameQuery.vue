<script setup lang="ts">
// A query's new name, and the pipelines that ask for it by the one it has. What is wrong with the
// name is said by the server, beside the field.
import { computed, ref, shallowRef } from 'vue'
import { failureOf, inLevel, type Issue, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { visible } from '../../text'
import type { Told } from '../../undos'
import { useUses } from '../pipelines/uses'

const props = defineProps<{ level: string; name: string; live: boolean }>()
const emit = defineEmits<{ cancel: []; done: [name: string, answer: Told] }>()
const to = ref(props.name)
const failure = shallowRef<Issue | null>(null)
const { alone, making } = useOneAtATime()
const { uses, failure: noUses } = useUses(props.level, { query: props.name })
/** Nobody renames it before they could see which pipelines use it, or that this is not known. */
const wait = computed(() => (uses.value || noUses.value ? null : 'Looking for the pipelines that use it'))

const rename = () => alone(async () => {
  const name = to.value.trim()
  failure.value = null
  if (!name || name === props.name) return
  try {
    emit('done', name, await post<Told>(inLevel(props.level, 'query', props.name, 'rename'), { to: name }))
  } catch (error) {
    failure.value = failureOf(error)
  }
})
</script>

<template>
  <FormBox :title="`Rename ${name}`" @cancel="emit('cancel')">
    <p class="muted">Its revisions, tags and links go with it. What asks for it by the old name finds none.<template v-if="live"> The rows on the page go, and their cursor closes.</template></p>
    <p v-if="uses?.said.length" role="alert"><b>{{ visible(uses.said.join(' ')) }}</b> A pipeline that runs it fails until it has the new name.</p>
    <p v-else-if="uses" class="muted">No pipeline runs it.</p>
    <p v-else-if="noUses" role="alert"><b>Whether a pipeline uses it is not known:</b> <SaidWords :text="noUses.message" />.</p>
    <p v-else class="muted">{{ wait }}…</p>
    <label class="stack">The new name<input v-model="to" class="line mono" type="text" maxlength="100" autocomplete="one-time-code" form="nowhere" spellcheck="false" :aria-invalid="!!failure"></label>
    <ErrorBox v-if="failure" :issue="failure" />
    <p class="small"><TypedCommand :command="`--tenant ${level} query rename ${name} ${/^[a-z0-9._-]+$/.test(to.trim()) ? to.trim() : 'NAME'}`" /></p>
    <div class="row end">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="confirm" look="main" :unavailable="making ?? wait ?? (to.trim() && to.trim() !== name ? null : 'Type another name')" @press="rename">Rename</KeyButton>
    </div>
  </FormBox>
</template>
