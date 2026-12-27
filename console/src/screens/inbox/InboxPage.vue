<script setup lang="ts">
// Screen 2: what was captured in a level and is not sorted yet, the last one first, each with what it
// may be filed as. The arrows walk the list; one key files the one the reader is at and goes to the
// next. Several that are ticked are filed or deleted as one change, with one Undo.
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel, post } from '../../api'
import { useAsked } from '../../behind'
import { useChanges } from '../../changes'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { shortDay } from '../../days'
import { useFilters } from '../../filters'
import { focusFrom, focusIfLost, isNobodys } from '../../focus'
import { useFilterKey } from '../../keys'
import { labelOf, notActive } from '../../levels'
import { holds, wordsOf } from '../../marks'
import { attempt } from '../../notices'
import { usePoll } from '../../poll'
import { goOn, toRow } from '../../rows'
import { visible } from '../../text'
import { ago, midnight, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import { capturing } from './capturing'
import type { Capture, Found, Sorted } from './shapes'
import SortCard from './SortCard.vue'
import { a, asked, AT_ONCE, deleted, filed, FOR_MANY, many, type Pick, pickOf } from './sorting'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const fixed = computed(() => notActive(props.level))

const { filtered, clear, one, typing } = useFilters(['kind'], ['text'])
const text = typing('text')
const kind = one('kind')
const textBox = useTemplateRef('textBox')
const another = useTemplateRef<{ $el: HTMLElement }>('another')
useFilterKey(() => textBox.value)

const found = shallowRef<Found | null>(null)
useKept('inbox', found)
const list = useTemplateRef('list')
const { failure, now } = usePoll<Found>({
  ask: (signal) => get(inLevel(props.level, 'inbox'), {}, signal),
  got: (answer) => {
    const isFirst = !found.value
    found.value = answer
    if (isFirst) void nextTick(begin)
  },
  every: () => 10_000,
})
/** Its reader came to sort: the arrows walk from the first one at once, unless they are elsewhere by then. */
function begin(): void {
  const first = list.value?.querySelector<HTMLElement>('a[href]')
  focusFrom(first)
  focusIfLost(first)
}
useAsked({ behind: () => !found.value, failure: () => failure.value })
const all = computed(() => found.value?.captures ?? [])
const rows = computed(() => {
  const words = wordsOf(text.value)
  return all.value.filter((each) => (!kind.value || each.kind === kind.value) && holds(`${each.name} ${each.tags}`, words))
})
const kinds = computed(() => {
  const counts = new Map<string, number>()
  for (const each of all.value) counts.set(each.kind, (counts.get(each.kind) ?? 0) + 1)
  if (kind.value && !counts.has(kind.value)) counts.set(kind.value, 0)
  return [{ value: '', label: 'All', count: all.value.length }, ...[...counts].sort(([one], [other]) => one.localeCompare(other)).map(([value, count]) => ({ value, label: value, count }))]
})

// -- the one that the reader is at
const at = ref<string | null>(null)
let went: readonly string[] = [] // with the last change
let back: string | undefined
/** The one it is; when it went, the one after it then, else the one before. One that an Undo brought back is
 * the one again. */
watch(rows, (now, before = []) => {
  back = now.find(({ id }) => went.includes(id) && !before.some((each) => each.id === id))?.id
  if (back) {
    at.value = back
    went = []
    return
  }
  if (now.some(({ id }) => id === at.value)) return
  const here = before.findIndex(({ id }) => id === at.value)
  const near = [...before.slice(here + 1), ...before.slice(0, Math.max(here, 0)).reverse()].find(({ id }) => now.some((each) => each.id === id))
  at.value = near?.id ?? now[0]?.id ?? null
}, { immediate: true, flush: 'sync' })
watch(rows, () => {
  if (back && list.value?.contains(document.activeElement)) void toRow(list.value, back)
  back = undefined
}, { flush: 'post' })
const current = computed(() => rows.value.find(({ id }) => id === at.value))
const place = computed(() => `${rows.value.findIndex(({ id }) => id === at.value) + 1} of ${rows.value.length.toLocaleString('en')}`)
function point(event: Event): void {
  const id = (event.target as Element | null)?.closest<HTMLElement>('[data-row]')?.dataset.row
  if (id) at.value = id
}
/** What was picked for one, until it is filed: also while its reader is at another. */
const picks = shallowRef(new Map<string, Pick>())
const pick = computed({
  get: () => (several.value ? forMany.value : current.value ? picks.value.get(current.value.id) ?? pickOf(current.value) : FOR_MANY),
  set: (picked) => {
    said.value = null
    if (several.value) forMany.value = picked
    else if (current.value) picks.value = new Map(picks.value).set(current.value.id, picked)
  },
})

// -- several of them
const ticked = ref(new Set<string>())
const chosen = computed(() => rows.value.filter(({ id }) => ticked.value.has(id)))
const hidden = computed(() => all.value.filter(({ id }) => ticked.value.has(id)).length - chosen.value.length)
const several = computed(() => chosen.value.length > 0)
const forMany = shallowRef<Pick>(FOR_MANY)
/** What a dry run said, until another thing is picked. */
const said = shallowRef<Sorted | null>(null)
function tick(ids: readonly string[], on: boolean): void {
  const now = new Set(ticked.value)
  for (const id of ids) if (on) now.add(id); else now.delete(id)
  ticked.value = now
  said.value = null
  if (!now.size) forMany.value = FOR_MANY
}
const most = computed(() => rows.value.slice(0, AT_ONCE).map(({ id }) => id))
const isAll = computed(() => most.value.length > 0 && most.value.every((id) => ticked.value.has(id)))
const allWords = computed(() => (rows.value.length > AT_ONCE ? `Select the first ${AT_ONCE}` : 'Select all'))

// -- what is done
const { change, changeOf, making, makingOf } = useChanges(() => props.level, now)
const those = computed(() => (several.value ? chosen.value : current.value ? [current.value] : []))
const lately = ref(0) // of how many the last change is
/** Do it to `captures`, and go to the next one. `inRow`: by the button of its own row. The card's is there for the
 * next one too, so a second press on that is none. */
async function make(what: 'sort' | 'delete', captures: readonly Capture[], body: object, says: (answer: Sorted) => string, inRow?: string): Promise<void> {
  const ids = captures.map(({ id }) => id)
  if (!making.value) lately.value = ids.length
  const asked = [['inbox', what], { captures: ids, ...body }, says] as const
  if (!ids.length || !await (inRow ? changeOf<Sorted>(inRow, ...asked) : change<Sorted>(...asked))) return
  const left = new Map(picks.value)
  for (const id of ids) left.delete(id)
  picks.value = left
  tick(ids, false)
  went = ids
  await nextTick()
  // from what was picked in the card, back to the list: an arrow would pick for the next one there
  if (isNobodys() || document.activeElement?.matches('.sort-card :not(.sort-ends *)')) await toRow(list.value, at.value ?? undefined)
  if (!rows.value.length) goOn(all.value.length ? textBox.value : another.value?.$el)
}
function file(captures: readonly Capture[], picked: Pick, inRow?: string): Promise<void> {
  return make('sort', captures, asked(picked), (answer) => filed(answer, picked.about), inRow)
}
const remove = () => make('delete', those.value, {}, deleted)
async function dry(): Promise<void> {
  const ids = chosen.value.map(({ id }) => id)
  await attempt(async () => {
    const answer = await post<Sorted>(inLevel(props.level, 'inbox', 'sort'), { captures: ids, ...asked(forMany.value), dry_run: true })
    if (ids.join() === chosen.value.map(({ id }) => id).join()) said.value = answer
  })
}
/** The next one, and after the last the first. */
async function skip(): Promise<void> {
  const here = rows.value.findIndex(({ id }) => id === at.value)
  at.value = rows.value[(here + 1) % rows.value.length]?.id ?? null
  await toRow(list.value, at.value ?? undefined)
}
const guessed = computed(() => rows.value.filter((each) => each.suggested).slice(0, AT_ONCE))
const cannotAll = computed(() => fixed.value ?? making.value ?? (guessed.value.length ? null : 'Nothing is suggested for any of them'))

const meta = (each: Capture) => [each.status, each.due && `due ${shortDay(each.due, midnight())}`, ...each.tags.split(', ').filter(Boolean).map((tag) => `#${visible(tag)}`)].filter(Boolean).join(' · ')
const line = computed(() => {
  const waiting = found.value?.waiting ?? 0
  if (making.value && lately.value > 10) return `${lately.value} are on their way: that takes some seconds, and goes on when you leave this page.`
  if (!waiting) return `What you capture in ${name.value} waits here until you sort it.`
  return `${many(waiting, 'unsorted capture')} in ${name.value}. Give each a kind, a link or an initiative, or delete it.`
})
</script>

<template>
  <section class="page inbox">
    <div class="row">
      <div class="grow">
        <h1>Inbox</h1>
        <div class="muted" role="status">{{ found ? line : `Asking for the captures of ${name}…` }}</div>
      </div>
      <KeyButton v-if="all.length" act="sortAll" :unavailable="cannotAll" @press="file(guessed, FOR_MANY)">Sort all by their suggestions</KeyButton>
    </div>
    <div v-if="fixed" class="personal-note">{{ fixed }}</div>
    <EmptyState v-if="found && !all.length" :title="`Inbox zero in ${name}`">
      <span>Everything you captured here has its place. Keep the next thought with <KeyHint act="capture" />, or with <TypedCommand :command="`--tenant ${level} capture &quot;Call Anna fri&quot;`" />.</span>
      <KeyButton ref="another" alike :unavailable="fixed" @press="capturing = { level }">Capture something</KeyButton>
    </EmptyState>
    <template v-else-if="found">
      <div class="row">
        <label class="check"><input type="checkbox" :checked="isAll" :disabled="!rows.length" @change="tick(most, !isAll)">{{ allWords }}</label>
        <label class="field find">
          <ShapeIcon shape="search" />
          <input ref="textBox" v-model="text" type="search" autocomplete="one-time-code" form="nowhere" aria-label="Find a capture" maxlength="200" placeholder="Find a capture">
          <KeyHint act="filter" />
        </label>
        <ChoiceRow v-model="kind" name="Captured as" act="type" :choices="kinds" chips />
        <KeyButton v-if="filtered" act="clearFilters" @press="clear">Show every capture</KeyButton>
      </div>
      <EmptyState v-if="!rows.length" title="No capture matches these filters." />
      <div v-else class="with-aside">
        <div class="stack grow">
          <ul ref="list" class="captures" aria-label="Captures" @focusin="point" @click="point">
            <li v-for="each in rows" :key="each.id" :data-row="each.id" data-del="row" :aria-current="!several && each.id === at || undefined">
              <input type="checkbox" :checked="ticked.has(each.id)" :aria-label="`Select ${visible(each.name)}`" @change="tick([each.id], !ticked.has(each.id))">
              <span class="pill">{{ visible(each.kind) }}</span>
              <div class="stack">
                <RouterLink class="strong" :to="openIn(level, { ...each, status: 'active' })">{{ visible(each.name) }}</RouterLink>
                <div class="row small">
                  <span class="muted"><span :title="wholeMoment(each.captured)">{{ ago(each.captured) }}</span>{{ meta(each) ? ` · ${meta(each)}` : '' }}</span>
                  <div v-if="each.suggested" class="suggested">
                    <span><span class="muted">Suggested:</span> {{ each.suggested === each.kind ? 'keep it ' : '' }}{{ a(each.suggested) }}{{ each.initiative ? `, in ${visible(each.initiative)}` : '' }}</span>
                    <KeyButton alike small :unavailable="fixed ?? makingOf(each.id)" @press="file([each], pickOf(each), each.id)">Use it<span class="hidden"> for {{ visible(each.name) }}</span></KeyButton>
                  </div>
                  <span v-else class="muted">No suggestion</span>
                </div>
              </div>
            </li>
          </ul>
          <p v-if="found.waiting > all.length" class="muted small" data-rest>These are the last {{ many(all.length, 'capture') }} of {{ found.waiting.toLocaleString('en') }}. The others show once some of these are sorted.</p>
          <p v-if="hidden" class="muted small">{{ hidden }} more {{ hidden === 1 ? 'is ticked, but does not show: it is' : 'are ticked, but do not show: they are' }} left alone.</p>
        </div>
        <SortCard
          v-if="those.length" v-model="pick" :level="level" :captures="those" :several="several" :place="several ? 'one change, one Undo' : place" :kinds="found.kinds" :fixed="fixed"
          :making="making ?? those.map(({ id }) => makingOf(id)).find(Boolean) ?? null" :said="said" @file="file(those, pick)" @skip="skip" @remove="remove" @dry="dry" @none="tick([...ticked], false)"
        />
      </div>
    </template>
  </section>
</template>
