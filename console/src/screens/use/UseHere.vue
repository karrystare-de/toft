<script setup lang="ts">
// "Use here" on something of personal's, in a tenant: the button, and the box that takes the
// tenant's own copy of it. Every page that shows such a thing has this one.
import { computed, onBeforeUnmount, ref } from 'vue'
import { useRouter } from 'vue-router'
import { type Failure, failureOf, inLevel, post } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { labelOf, notActive } from '../../levels'
import { changed, nextAct, tellNotDone } from '../../notices'
import { askAgain } from '../../poll'
import { visible } from '../../text'
import { takenBack } from '../../undos'
import { openIn } from '../artifacts/address'
import { type Copied, type Theirs } from './shapes'
import UseBox from './UseBox.vue'

const props = defineProps<{
  level: string
  of: Theirs
  /** One of many on a page, which stays where it is once the copy is there. */
  many?: boolean
}>()
/** There is one more in the level, or one less: the copy was made, or taken back. */
const emit = defineEmits<{ made: [] }>()
const router = useRouter()
const cannot = computed(() => notActive(props.level)
  ?? (props.of.status !== 'active' ? `It is ${props.of.status}: only what is active is copied` : null))

const using = ref(false)
let opened = 0 // the box that is open, by its number: a copy that comes later is another one's
let left = false
onBeforeUnmount(() => { left = true })
function open(): void {
  opened += 1
  using.value = true
}

/** Take the copy under the name `to`: why there is none, when the box that asked is still there. */
async function take(to: string): Promise<Failure | null> {
  const { level, of, many } = props
  const mine = opened
  const isHere = () => !left && using.value && opened === mine
  let copy: Copied
  try {
    copy = await post<Copied>(inLevel(level, 'use'), { of: of.id, to })
  } catch (error) {
    const failure = failureOf(error)
    if (isHere()) return failure
    tellNotDone(level, failure, of.name, 'copied')
    return null
  }
  const goes = isHere() && !many
  const address = openIn(level, { ...copy, kind: of.kind, status: 'active' })
  const isShown = () => router.currentRoute.value.path === router.resolve(address).path
  const back = takenBack(level, copy, undefined, async (undo) => {
    await undo() // it archives the copy
    emit('made')
    askAgain() // the page may have closed what heard that, and goes on telling of the copy
    if (isShown()) await router.push(openIn(level, of)) // the copy's page has nothing to show now
  })
  changed(
    `Copied ${visible(of.name)} into ${visible(labelOf(level))} as ${visible(copy.name)} (tenant.use_here).`, back,
    { act: goes ? undefined : nextAct('Open', () => router.push(address)), warnings: copy.warnings },
  )
  emit('made')
  if (isHere()) using.value = false
  if (goes) await router.push(address)
  return null
}
</script>

<template>
  <KeyButton v-if="many" alike small :unavailable="cannot" @press="open">Use here<span class="hidden">: {{ visible(of.name) }}</span></KeyButton>
  <KeyButton v-else act="useHere" look="main" :unavailable="cannot" @press="open">Use here</KeyButton>
  <UseBox v-if="using" :level="level" :of="of" :take="take" @cancel="using = false" />
</template>
