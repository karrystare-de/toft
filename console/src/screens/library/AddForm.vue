<script setup lang="ts">
// Files that are to be added: dropped, picked, or named by a path. Each says what adding it would
// do before anything is sent: which is here already, which is too large, and which title is taken.
import { computed, nextTick, onMounted, ref, useId, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ConfirmBox from '../../components/ConfirmBox.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useForm } from '../../forms'
import { labelOf, pageIn } from '../../levels'
import { attempt } from '../../notices'
import { humanSize } from '../../size'
import { many as counted, visible } from '../../text'
import { copyCommand } from '../runs/again'
import { tagsIn } from '../artifacts/tagged'
import TagField from '../artifacts/TagField.vue'
import { fileOf, isBack, isOneFile, keyIn, outOf, type Row, titleIn, type Titles, useAdding } from './adding'
import { addCommand, whole } from './command'
import { addFiles } from './copying'
import GivePlace from './GivePlace.vue'
import { bareOf, briefly, type TakesOver } from './shapes'
import TypeSign from './TypeSign.vue'
import { AT_ONCE } from './weighing'

const props = defineProps<{ level: string; files: readonly File[]; folders: readonly string[]; path?: string }>()
/** `begun`: some are on their way. */
const emit = defineEmits<{ begun: []; done: [] }>()
const router = useRouter()
const adding = useAdding(props.level, (file) => titleIn(now.titles, file))
const { rows, going, limit, failure, looking, over } = adding
const place = useTemplateRef<{ waits: () => string; focus: () => void }>('place')
// not the files: they are given again, and each then has the title that was typed for it
const form = useForm({
  level: props.level, form: 'library.add', name: 'files to add', begins: () => ({ source: '', tags: '', titles: {} as Titles }), close: () => undefined, first: () => null,
  holds: (): string[] => [...rows.value.map(fileOf), place.value?.waits() ?? ''].filter(Boolean), isOne: isOneFile,
})
const { now } = form
watch(() => now.titles, (titles, had) => { // it says another one: a file that is in it already has the title of that
  adding.retitleAll(rows.value.filter((row) => titleIn(titles, fileOf(row)) !== titleIn(had, fileOf(row))))
})
watch(() => rows.value.length > 0, (is) => { if (is) form.meetsFirst() })
/** What was typed and does not show, as it is for files that are not given yet. */
const told = computed(() => (now.source || now.tags ? rows.value.length : rows.value.some((row) => titleIn(now.titles, fileOf(row)) !== undefined)) ? null : 'Give the files again: what you typed for them is filled in then.')
const library = computed(() => `${visible(labelOf(props.level))}’s library`)

const box = useTemplateRef('box')
const folders = ref<readonly string[]>(props.folders)
const id = useId()
const titleOf = (row: Row) => box.value?.querySelector<HTMLInputElement>(`[id="${id}-${row.key}"]`)
const toTitle = async (row: Row) => {
  await nextTick()
  titleOf(row)?.focus()
  titleOf(row)?.select()
}
function take(files: readonly File[], others: readonly string[] = []): void {
  folders.value = others
  const before = rows.value.length
  adding.take(files)
  const first = rows.value[before]
  if (first) void toTitle(first)
}
defineExpose({ take })
onMounted(() => {
  if (props.files.length) take(props.files, props.folders)
  else if (props.path) void attempt(() => adding.takePath(props.path ?? '')).then(() => { if (rows.value[0]) void toTitle(rows.value[0]) })
  else place.value?.focus()
})
const details = computed(() => ({ source: now.source.trim(), tags: tagsIn(now.tags) }))
const only = (titles: Titles = {}, is: (file: string) => boolean): Titles => Object.fromEntries(Object.entries(titles).filter(([file]) => is(file)))
/** Whether a title is this file's, and no other one's in the form. */
const isIts = (row: Row) => (file: string) => isOneFile(file, fileOf(row)) && !rows.value.some((other) => other !== row && fileOf(other) === file)
function entitle(row: Row, title: string): void {
  for (const file of Object.keys(now.titles).filter(isIts(row))) if (file !== fileOf(row)) Reflect.deleteProperty(now.titles, file)
  now.titles[fileOf(row)] = title
  adding.retitle(row, title, 'typed')
}
const command = computed(() => {
  const [only] = rows.value
  return only && rows.value.length === 1 && typeof only.from === 'string' && !outOf(only) ? addCommand(props.level, only, details.value) : null
})
const copy = () => void attempt(() => copyCommand(props.level, whole(command.value ?? '')))

function drop(row: Row): void {
  const at = rows.value.indexOf(row)
  const itsToo = rows.value.filter((other) => other !== row && other.title === titleIn(now.titles, fileOf(other))).map((other) => keyIn(now.titles, fileOf(other)))
  now.titles = only(now.titles, (file) => !isOneFile(file, fileOf(row)) || itsToo.includes(file)) // it may be in the form twice
  adding.drop(row)
  const next = rows.value[at] ?? rows.value[at - 1]
  void nextTick(() => ((next && titleOf(next)) ?? place.value)?.focus())
}
const { aloneOf, makingOf } = useOneAtATime()
/** Take one out of the trash: the same file, in place of adding it again, or the one that
 * documents show by the title that this one is to have. */
const restore = (id: string) => aloneOf(id, async () => {
  if (await attempt(() => post(inLevel(props.level, 'library', id, 'restore'), {}))) await adding.settle()
})
/** What becomes of the documents that show another file by a title, once this one has it. */
function switches({ by, documents, trashed }: TakesOver): string {
  const one = documents === 1
  return `${visible(by)} ${one ? 'shows' : 'show'} another file by that title, which ${trashed ? 'is in the trash' : 'had it before'}. Once this one has it, ${one ? 'it shows' : 'they show'} this one instead.`
}

const asking = ref<Row | null>(null)
const working = ref(false)
/** Add them all, once each has a title that is free and an answer to its size. */
async function add(): Promise<void> {
  if (working.value || cannot.value) return
  working.value = true
  const known = await adding.settle()
  working.value = false
  if (!known || !going.value.length) return
  const next = adding.next()
  if (next && 'title' in next) return toTitle(next.title)
  if (next) {
    asking.value = next.size
    return
  }
  const [files, said, left] = [adding.files(), details.value, rows.value.length - going.value.length]
  // not given again yet: the source and the tags were typed for all
  const absent = [...new Set([...Object.keys(now.titles), ...form.cameWith()])].filter((file) => !rows.value.some((row) => isOneFile(file, fileOf(row))))
  const again = form.letGo()
  const keep = (its: readonly string[]) => again(its, (typed) => ({ ...typed, titles: only(typed.titles, (file) => its.some((one) => isOneFile(one, file))) }))
  if (absent.length) keep(absent)
  void addFiles(props.level, files, said, {
    left, open: (made) => router.push(pageIn(props.level, 'library', made)),
    back(refused) {
      return keep(refused.map(({ name, bytes, from }) => fileOf({ name, bytes, path: typeof from === 'string' ? from : null }))) === 'kept'
    },
  })
  emit('begun')
}
function answer(yes: boolean): void {
  if (asking.value) asking.value.yes = yes
  asking.value = null
  if (going.value.length) void add()
}
const others = computed(() => going.value.length - 1)
const cannot = computed(() => (working.value ? 'toft looks at them first' : going.value.length ? null : rows.value.length ? 'None of these can be added' : 'Give a file first'))
const act = computed(() => (going.value.length > 1 ? `Add ${counted(going.value.length, 'file')}` : going.value.length ? 'Add it' : 'Add'))
const forAll = computed(() => (going.value.length > 1 ? `for all ${going.value.length}` : 'if you like'))
const moved = computed(() => going.value.some((row) => row.move))
</script>

<template>
  <FormBox :title="`Add files to ${library}`" class="adding" @cancel="emit('done')">
    <div ref="box" class="stack">
      <p class="muted">{{ moved ? 'Each is kept once in toft. What you move goes from where it is.' : 'Each is copied into toft and kept once. The originals stay where they are.' }}</p>
      <KeptHere :form="form" :told="told" />
      <GivePlace ref="place" :level="level" of="library.add" :look="adding.takePath" @take="take" />
      <p v-if="folders.length" class="small waits" role="alert">
        {{ folders.map((name) => `“${visible(name)}”`).join(', ') }} {{ folders.length === 1 ? 'is a folder' : 'are folders' }}: open {{ folders.length === 1 ? 'it' : 'them' }} and drop the files in {{ folders.length === 1 ? 'it' : 'them' }}.
        A whole folder is kept with <TypedCommand :command="`--tenant ${level} storage copy-in SCOPE PATH`" />.
      </p>
      <p v-if="over" class="small waits" role="alert">{{ AT_ONCE }} files go at once, so {{ counted(over, 'file') }} did not fit. Add these, then give the others.</p>

      <ul v-if="rows.length" class="to-add" aria-label="Files to add">
        <li v-for="row in rows" :key="row.key">
          <TypeSign :name="row.name" />
          <div class="stack grow">
            <template v-if="isBack(row)">
              <div class="row"><span class="grow">{{ visible(row.name) }}</span><span class="muted">{{ humanSize(row.bytes) }}</span></div>
              <span class="small">It is the file that {{ briefly(visible(row.said?.there?.title ?? '')) }} is missing: that one gets it back.</span>
            </template>
            <template v-else-if="!outOf(row)">
              <div class="row">
                <input :id="`${id}-${row.key}`" class="line grow" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere" :value="row.title" :aria-label="`Title of ${visible(row.name)}`" :aria-invalid="!!adding.wrong(row) || undefined" @input="entitle(row, ($event.target as HTMLInputElement).value)">
                <select v-if="row.path !== null" v-model="row.move" :aria-label="`Copy or move ${visible(row.name)}`">
                  <option :value="false">Copy it</option><option :value="true">Move it</option>
                </select>
                <span v-else class="muted">copied</span>
                <span class="muted">{{ humanSize(row.bytes) }}</span>
              </div>
              <span v-if="row.path !== null" class="mono muted under">{{ visible(row.path) }}</span>
              <span v-if="row.move" class="small waits">It goes from there once its copy is whole. No Undo brings it back.</span>
              <span v-if="row.said?.asks && row.yes === null && limit" class="small waits">{{ humanSize(row.bytes) }} is more than {{ humanSize(limit) }}: toft asks before it copies it.</span>
              <span v-if="row.reading" class="small muted">Looking whether it is here already…</span>
              <div v-if="row.said?.takes_over" class="small waits stack of-file" role="alert">
                <span>{{ switches(row.said.takes_over) }}</span>
                <div class="row">
                  <KeyButton v-if="row.said.free" alike small @press="adding.retitle(row, row.said?.free ?? ''); toTitle(row)">Call it “{{ visible(row.said.free) }}”</KeyButton>
                  <KeyButton v-if="row.said.takes_over.trashed" alike small :unavailable="makingOf(row.said.takes_over.id)" @press="restore(row.said.takes_over.id)">Restore the other one</KeyButton>
                </div>
              </div>
              <div v-if="adding.wrong(row)" class="error small" role="alert">
                <span><SaidWords :text="adding.wrong(row)?.message ?? ''" /></span>
                <div class="fix">
                  <template v-if="row.said?.free"><b>How to fix:</b> give it another title. <KeyButton alike small @press="adding.retitle(row, row.said?.free ?? ''); toTitle(row)">Call it “{{ visible(row.said.free) }}”</KeyButton></template>
                  <template v-else><b>How to fix:</b> <SaidWords :text="adding.wrong(row)?.hint ?? ''" /></template>
                </div>
              </div>
            </template>
            <template v-else>
              <div class="row"><s class="grow muted">{{ visible(row.name) }}</s><span class="muted">{{ humanSize(row.bytes) }}</span></div>
              <div class="row small">
                <template v-if="outOf(row) === 'here'">
                  <span>Here already, as {{ briefly(visible(row.said?.there?.title ?? '')) }}. Nothing is added.</span>
                  <RouterLink class="button small" :to="pageIn(level, 'library', row.said?.there?.id ?? '')">Open that one<span class="hidden">, {{ visible(bareOf(row.said?.there?.title ?? '')) }}</span></RouterLink>
                </template>
                <template v-else-if="outOf(row) === 'trash'">
                  <span>Here already, in the trash, as {{ briefly(visible(row.said?.there?.title ?? '')) }}.</span>
                  <KeyButton alike small :unavailable="makingOf(row.said?.there?.id ?? '')" @press="restore(row.said?.there?.id ?? '')">Restore it instead<span class="hidden">, {{ visible(row.name) }}</span></KeyButton>
                </template>
                <template v-else-if="outOf(row) === 'no'">
                  <span>Left out: you said no to {{ humanSize(row.bytes) }}.</span>
                  <KeyButton alike small @press="row.yes = null; asking = row">Ask me again<span class="hidden">, {{ visible(row.name) }}</span></KeyButton>
                </template>
                <ErrorBox v-else-if="row.said?.refused" :issue="row.said.refused" />
              </div>
            </template>
          </div>
          <KeyButton alike look="bare" :label="`Leave out ${visible(row.name)}`" @press="drop(row)">×</KeyButton>
        </li>
      </ul>
      <template v-if="going.length">
        <div class="row for-all">
          <label class="stack of-file grow"><span class="muted">Source · {{ forAll }}</span>
            <input v-model="now.source" class="line" type="text" maxlength="1000" autocomplete="one-time-code" form="nowhere" aria-label="Source" placeholder="An address, or who sent it"></label>
          <label class="stack of-file grow"><span class="muted">Tags, with commas between · {{ forAll }}</span>
            <TagField v-model="now.tags" several :level="level" label="Tags" :maxlength="1000" placeholder="lake, meetings" /></label>
        </div>
        <div v-if="command" class="command">
          <span class="grow"><TypedCommand :command="command" /></span>
          <KeyButton act="copyCall" small @press="copy">Copy the command</KeyButton>
        </div>
      </template>
      <ErrorBox v-if="failure" :issue="failure" />
    </div>
    <div class="row ends">
      <span class="grow muted" role="status">{{ working || (looking && !rows.every((row) => row.said)) ? 'Looking at them…' : '' }}</span>
      <KeyButton act="cancel" @press="emit('done')">Cancel</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="cannot" @press="add">{{ act }}</KeyButton>
    </div>
    <ConfirmBox
      v-if="asking" :key="asking.key" over :title="`${asking.move ? 'Move' : 'Copy'} ${humanSize(asking.bytes)} into ${library}?`"
      keep="Leave it out" :does="asking.move ? 'Move it' : 'Copy it'" @keep="answer(false)" @act="answer(true)"
    >
      <span>
        “{{ visible(asking.name) }}” is more than {{ humanSize(limit ?? 0) }}, so toft asks first.
        {{ others > 0 ? `The other ${others === 1 ? 'one is' : `${others} are`} added either way.` : '' }}
      </span>
    </ConfirmBox>
  </FormBox>
</template>
