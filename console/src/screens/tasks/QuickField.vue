<script setup lang="ts">
// One value that is typed and kept at once: Enter keeps it, and so does leaving the field; Esc puts
// back what it was. What was refused stays in the field, with why.
import { onBeforeUnmount, ref, shallowRef, useId } from 'vue'
import type { Failure } from '../../api'
import SaidWords from '../../components/SaidWords.vue'
import { tellNotDone } from '../../notices'
import { visible } from '../../text'
import { askBeforeLosing } from '../../unsaved'

const props = defineProps<{
  level: string; label: string; value: string; placeholder: string; fixed: string | null; short?: boolean; maxlength?: number
  /** Keep it: whether it was done. Why not goes to `refused`; `began` is what it showed as its reader began to type. */
  keep: (text: string, refused: (failure: Failure) => void, began: string) => Promise<boolean>
}>()
const typed = ref<string | null>(null) // null: it shows what there is
askBeforeLosing(() => typed.value !== null && typed.value.trim() !== props.value)
const why = shallowRef<Failure | null>(null)
const id = useId()
let asked: string | null = null // it is being kept, or was refused: not to be asked for again
let left = false
let began = ''

function type(event: Event): void {
  if (typed.value === null) began = props.value
  typed.value = (event.target as HTMLInputElement).value
  why.value = null
  asked = null
}
function putBack(): void {
  typed.value = why.value = asked = null
}
async function send(): Promise<void> {
  const text = typed.value
  if (text === null || text === asked || props.fixed) return
  if (text.trim() === props.value) return putBack()
  asked = text
  const done = await props.keep(text.trim(), (failure) => {
    if (left) tellNotDone(props.level, failure, `“${visible(text)}”`, 'kept') // nobody sees the field any more
    else if (typed.value === text) why.value = failure
  }, began)
  if (done && typed.value === text) putBack()
}
onBeforeUnmount(() => {
  void send()
  left = true
})
</script>

<template>
  <div class="stack quick" :class="{ wrong: why }">
    <input
      type="text" class="line" :class="{ short }" :aria-label="label" :value="typed ?? value" :placeholder="placeholder" :readonly="!!fixed" :title="fixed ?? undefined"
      autocomplete="one-time-code" form="nowhere" :maxlength="maxlength ?? 200" :aria-invalid="!!why" :aria-describedby="why ? id : undefined"
      @input="type" @keydown.enter.prevent="send" @keydown.esc.stop.prevent="putBack" @blur="send"
    >
    <div v-if="why" :id="id" class="problem" role="alert"><SaidWords :text="[why.message, why.hint].filter(Boolean).join('. ')" /></div>
  </div>
</template>
