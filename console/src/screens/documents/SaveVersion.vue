<script setup lang="ts">
// Keep the text as a version. Its key does so at once, and the cursor stays where it is: the notice
// offers a name for that version then. The button asks for a name first.
import { nextTick, onBeforeUnmount, shallowRef, useTemplateRef, watch } from 'vue'
import { type Failure, inLevel, post } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { focusedNow, useKey } from '../../keys'
import { attempt, awayFrom, nextAct, type Notice, tell, withdraw } from '../../notices'
import NameForm from '../artifacts/NameForm.vue'
import type { Keeper } from './keeper'
import type { Saved } from './shapes'

const props = defineProps<{ keeper: Keeper | null; fixed: string | null }>()
const emit = defineEmits<{ saved: [] }>()
const LONGEST = 100 // characters of a name, as docs.save takes
/** What a name is typed for: a version that is kept already, or the text as it is. */
interface Naming { version?: number; from: HTMLElement | null }
const naming = shallowRef<Naming | null>(null)
const button = useTemplateRef('button')
/** A name can be typed; the focus is back where it was after that, and in a text its cursor. */
function ask(one: Naming): void { naming.value = one }
function close(): void {
  const from = naming.value?.from
  naming.value = null
  void nextTick(() => (from?.isConnected ? from : button.value)?.focus())
}

let going = false // one at a time, also for a key that is pressed again at once
let sent: string | undefined // the text of the one before
let wanted: Keeper | null = null // whose key was pressed while one was on its way
async function cut(name?: string, refused?: (why: Failure) => void): Promise<Saved | undefined> {
  if (going) return undefined
  going = true
  let saved: Saved | undefined
  sent = props.keeper?.text()
  await attempt(async () => (saved = await props.keeper?.keepVersion(name)), refused)
  over()
  return saved
}
/** Nothing is on its way: what was typed since is kept now, when the key asked for that. */
function over(): void {
  going = false
  const { keeper } = props
  const isNew = wanted !== null && wanted === keeper && keeper.text() !== sent
  wanted = null
  if (isNew) void nextTick(keepNow) // after what is said of the one before
}
const nothingNew = (version: number) => `Nothing changed since version ${version}.`
/** Say what came of it, which may have the name of a version. */
const say = (keeper: Keeper | null, isNew: boolean, text: string, more: { hint?: string; act?: Notice['act'] } = {}): void =>
  tell(text, { ...more, on: awayFrom(keeper?.level ?? null, isNew ? 'a version of a document was kept.' : 'a version of a document has this text already.') })

/** What the notice offers of the version that the key kept. */
let offer: Notice['act']
const letGo = () => { withdraw(offer); offer = undefined }
async function keepNow(): Promise<void> {
  if (going) {
    wanted = props.keeper
    return
  }
  const at = focusedNow()
  const { keeper } = props
  const [from, id] = [at instanceof HTMLElement && at !== document.body ? at : null, keeper?.id]
  const saved = await cut()
  if (!saved) return
  const { version, name } = saved
  const isHere = !!button.value && props.keeper?.id === id // a name is not typed yet, nor the page left
  offer = isHere && !name ? nextAct('Name it', () => ask({ version, from })) : undefined
  say(keeper, saved.new, saved.new ? `Kept version ${version} (docs.save).` : nothingNew(version), { act: offer })
  emit('saved')
}
watch(() => props.keeper?.id, () => { letGo(); naming.value = null })
onBeforeUnmount(letGo)
useKey(() => (naming.value ? 'keepVersion' : undefined), keepNow, { does: () => 'Save version', inWord: true })

async function save(called: string, _: string, refused: (why: Failure) => void): Promise<boolean> {
  const version = naming.value?.version
  if (version !== undefined) return name(version, called, refused)
  const { keeper } = props
  const saved = await cut(called || undefined, refused)
  if (!saved) return false
  if (saved.new) say(keeper, true, `Kept version ${saved.version}${saved.name ? ` “${saved.name}”` : ''} (docs.save).`, { hint: 'Every version stays: Versions compares them, and brings one back.' })
  else say(keeper, false, called ? `Version ${saved.version} is called “${called}” now (docs.save).` : nothingNew(saved.version))
  emit('saved')
  return true
}
/** Name a version that is kept: what was typed since is no part of it. */
async function name(version: number, called: string, refused: (why: Failure) => void): Promise<boolean> {
  const { keeper } = props
  if (!keeper || going) return false
  going = true
  const isDone = await attempt(() => post(inLevel(keeper.level, 'documents', keeper.id, 'name_version'), { of_version: version, name: called }), refused)
  over()
  if (!isDone) return false // the form has it still
  tell(`Version ${version} is called “${called}” now (docs.name_version).`, { on: awayFrom(keeper.level, 'a version of a document has a name now.') })
  emit('saved')
  return true
}
</script>

<template>
  <NameForm
    v-if="naming && keeper" :key="naming.version" :level="keeper.level" form="docs.save" :of="`${keeper.id} ${naming.version ?? ''}`" called="a version’s name"
    :label="naming.version ? `Name version ${naming.version}` : 'Name this version, or leave it empty'" does="Save"
    :optional="!naming.version" :maxlength="LONGEST" :save="save" @cancel="close"
  />
  <KeyButton v-else ref="button" act="keepVersion" :unavailable="fixed" :by-key="keepNow" @press="ask({ from: null })">Save version</KeyButton>
</template>
