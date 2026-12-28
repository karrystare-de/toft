<script setup lang="ts">
// What a tenant can take from Personal, in one list over its day. Each is copied by itself, with the box and
// the Undo that its own page has (`UseHere`), so this one stays until it is left.
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import WarningList from '../../components/WarningList.vue'
import { labelOf } from '../../levels'
import { holds, wordsOf } from '../../marks'
import { usePoll } from '../../poll'
import { inWords, visible } from '../../text'
import { openIn } from '../artifacts/address'
import { bare, type FromPersonal } from '../use/shapes'
import UseHere from '../use/UseHere.vue'

const props = defineProps<{ level: string }>()
/** `made`: there is one more copy, or one less. */
const emit = defineEmits<{ made: []; close: [] }>()
const here = computed(() => visible(labelOf(props.level)))
const text = ref('')
/** What the list is of: all that Personal has, or, where that is more than one list, what has these words. */
const asked = ref('')
const isCut = ref(false)
let pause: number | undefined
watch(text, (typed) => {
  clearTimeout(pause)
  if (isCut.value) pause = window.setTimeout(() => { asked.value = typed.trim() }, 150)
})
onBeforeUnmount(() => clearTimeout(pause))
const found = shallowRef<(FromPersonal & { of: string }) | null>(null)
const { failure, warnings, now } = usePoll({
  ask: async (signal) => {
    const of = asked.value
    return { ...await get<FromPersonal>(inLevel(props.level, 'use', 'theirs'), { words: of || null }, signal), of }
  },
  got: (answer) => {
    found.value = answer
    if (!answer.of) isCut.value = answer.more
  },
  every: () => null,
  key: () => asked.value,
  own: 'all',
})
/** The list is not of what is typed yet: none that shows is no sign that there is none. */
const isLooking = computed(() => isCut.value && !failure.value && text.value.trim() !== found.value?.of)
const all = computed(() => found.value?.theirs.map((one) => ({ ...one, called: bare(one.name), kind: null, status: 'active' })) ?? [])
const rows = computed(() => all.value.filter(({ type, called }) => holds(`${inWords(type)} ${called}`, wordsOf(text.value))))
async function made(): Promise<void> {
  emit('made')
  await now()
}
</script>

<template>
  <FormBox title="Pick from Personal" @cancel="emit('close')">
    <p class="muted">{{ here }} gets a copy of its own of each that you take. A change of one is no change of the other.</p>
    <ErrorBox v-if="failure" :issue="failure"><KeyButton v-if="failure.passing" act="tryAgain" small @press="now">Try again</KeyButton></ErrorBox>
    <WarningList :warnings="warnings" />
    <template v-if="all.length || isCut">
      <label class="field">
        <ShapeIcon shape="search" />
        <input v-model="text" type="search" aria-label="Find one by its name" placeholder="Find one by its name" maxlength="200" autocomplete="one-time-code" form="nowhere">
      </label>
      <ul class="start-theirs" aria-label="What Personal has">
        <li v-for="one in rows" :key="one.id">
          <span class="muted small">{{ inWords(one.type) }}</span> <span class="grow"><RouterLink :to="openIn(level, one)">{{ visible(one.called) }}</RouterLink><span v-if="one.copy" class="small"> · here as {{ visible(one.copy.name) }}</span></span>
          <UseHere :level="level" :of="one" many @made="made" />
        </li>
      </ul>
      <p v-if="isLooking" class="muted small" role="status">Looking through all that Personal has…</p>
      <p v-else-if="!rows.length" class="muted" role="status">None of them has “{{ visible(text) }}” in its name.</p>
      <p v-else-if="found?.more" class="small">Not all of them are listed. Type more of a name to find the others.</p>
    </template>
    <p v-else-if="found && !warnings.length">Personal has no query, pipeline, preset or template yet. What you make there, every tenant can use.</p>
    <p v-else-if="!failure" class="muted" role="status">Asking what Personal has…</p>
    <p class="muted small">A document has Use here on its own page. If you want none of them, dismiss the card when the rest is done.</p>
    <div class="row ends"><KeyButton act="cancel" @press="emit('close')">Close</KeyButton></div>
  </FormBox>
</template>
