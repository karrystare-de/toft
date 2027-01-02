<script setup lang="ts">
// What was typed and the document does not take: why, and what can be done with it. It stays in
// the editor all the while, and is sent again by itself.
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { isAwayNow, isOlder } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOneAtATime } from '../../changes'
import { attempt, awayFrom, tell } from '../../notices'
import { openIn } from '../artifacts/address'
import type { Keeper } from './keeper'

const props = defineProps<{
  keeper: Keeper; title: string; kind: string
  /** What a new document gets besides the text, and what is said of that. */
  besides?: { given: object; said: string } | null
}>()
const emit = defineEmits<{ dropped: [] }>()
const router = useRouter()
const failure = computed(() => props.keeper.state.failure)
const trying = ref(false)
const dropping = ref(false)
const stopped = computed(() => isAwayNow(failure.value))
const becomes = computed(() => {
  if (isOlder.value) return 'is to be copied before you reload the page.'
  if (props.keeper.state.stuck) return 'is sent again once you change it.'
  return stopped.value ? 'is sent once the console answers again.' : 'is sent again by itself until it is.'
})
/** Where another document would do: of a level that takes none, there is no use in one. */
const isDocument = computed(() => failure.value?.code.startsWith('DOCUMENT_') ?? false)

async function again(): Promise<void> {
  trying.value = true
  await props.keeper.again().catch(() => {}) // the box says why, as before
  trying.value = false
}
async function copy(): Promise<void> {
  if (await attempt(() => navigator.clipboard.writeText(props.keeper.text()))) tell('Copied the text.')
}
const { alone, making } = useOneAtATime()
const keepAsNew = () => alone(async () => {
  const { keeper, kind, besides } = props // this box is gone by then
  const title = `${props.title} (kept ${new Date().toLocaleString('sv').slice(0, 16)})`
  if (!await attempt(() => keeper.keepAsNew(title, kind, besides?.given))) return
  tell(`Kept the text as “${title}” (docs.new).`, { hint: besides?.said, on: awayFrom(keeper.level, 'a text was kept as a new document.') })
  await router.push(openIn(keeper.level, { id: keeper.id, type: 'document', kind })) // it goes on there
})
</script>

<template>
  <div v-if="failure" class="unkept">
    <ErrorBox :issue="failure" />
    <p>What you typed is not in the document yet. It stays here, and {{ becomes }}</p>
    <div class="row">
      <KeyButton alike :unavailable="trying ? 'It is being sent' : null" @press="again">Send it now</KeyButton>
      <KeyButton act="copyText" :look="stopped ? 'main' : undefined" @press="copy">Copy the text</KeyButton>
      <KeyButton v-if="isDocument" act="add" :unavailable="making" @press="keepAsNew">Keep it as a new document</KeyButton>
      <KeyButton alike look="danger" @press="dropping = true">Let it go…</KeyButton>
    </div>
    <ConfirmBox v-if="dropping" title="Let go of what you typed?" keep="Keep it" does="Let it go" danger @keep="dropping = false" @act="emit('dropped')">
      It is in no version and no draft: it would be gone.
    </ConfirmBox>
  </div>
</template>
