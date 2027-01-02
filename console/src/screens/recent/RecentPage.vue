<script setup lang="ts">
// Everything that was opened lately in a level: what the menu's Recent has the newest of. By day, each once a day,
// and what is pinned is here too.
import { computed, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { near } from '../../days'
import { useFilters } from '../../filters'
import { useFilterKey, useKey } from '../../keys'
import { labelOf, notActive } from '../../levels'
import { holds, wordsOf } from '../../marks'
import { type Pages, pagesOf, type Recent } from '../../pages'
import { usePinning } from '../../pinning'
import { calledIn, iconOf, isPersonals, keyOf, wayTo, wordOf } from '../../quicks'
import { usePoll } from '../../poll'
import { inRow } from '../../rows'
import { many, number, visible } from '../../text'
import { clockOf, midnight, wholeMoment } from '../../time'
import { useKept } from '../../visits'

const props = defineProps<{ level: string }>()
const MOST = 100 // all that a level keeps
const name = computed(() => visible(labelOf(props.level)))
const found = shallowRef<Pages | null>(null)
useKept('recent', found)
const { failure, now } = usePoll<Pages>({
  ask: (signal) => get(inLevel(props.level, 'pages'), { limit: MOST, by_day: true }, signal),
  got: (answer) => { found.value = answer },
  every: () => 30_000,
})
watch(() => pagesOf(props.level), () => void now()) // a pin was turned, or a page opened beside this one

const all = computed(() => found.value?.recent ?? [])
const pins = computed(() => new Map((pagesOf(props.level) ?? found.value)?.pins.map((one) => [keyOf(one), one])))
const { pin, takeOff, forget, makingOf } = usePinning(() => props.level)
const turn = (one: Recent) => {
  const its = pins.value.get(keyOf(one))
  return its ? takeOff(its) : pin(one)
}
const rowKey = inRow('pin')
useKey(() => 'pin', rowKey.press, { ...rowKey, spare: true })
const cannotForget = computed(() => notActive(props.level) ?? (all.value.length ? null : 'Nothing is in it') ?? makingOf('recent'))

// -- its filters, neither of which is in the address: this is a list to look something up in
const { filters, filtered, pick, clear, typing } = useFilters([], ['text', 'kind'])
const text = typing('text')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value, () => !!all.value.length)
const KINDS = [['screen', 'Pages'], ['list', 'Filtered lists'], ['document', 'Documents'], ['query', 'Queries'], ['lake_table', 'Tables'], ['profile', 'Profiles'], ['run', 'Runs']] as const
const sortOf = ({ type }: Recent) => (KINDS.some(([sort]) => sort === type) ? type : 'other')
const words = computed(() => wordsOf(filters.value.text))
const named = computed(() => all.value.filter((one) => holds(calledIn(one), words.value)))
const chips = computed(() => [['', 'All'] as const, ...KINDS, ['other', 'Other things'] as const]
  .map(([sort, label]) => ({ sort, label, count: named.value.filter((one) => !sort || sortOf(one) === sort).length }))
  .filter(({ sort, count }) => count || !sort || sort === filters.value.kind))
const rows = computed(() => named.value.filter((one) => !filters.value.kind || sortOf(one) === filters.value.kind))
const days = computed(() => {
  const today = midnight()
  return [...new Set(rows.value.map(({ day }) => day))].map((day) => ({
    day, name: near(day, today).replace(/^./, (first) => first.toUpperCase()), its: rows.value.filter((one) => one.day === day),
  }))
})
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <h1>Recent: all of them</h1>
        <div class="muted">{{ found ? all.length ? `The last ${number(all.length)} that were opened in ${name}, each once a day.` : `What is opened in ${name}.` : failure ? 'It can’t be shown now.' : `Asking what was opened in ${name}…` }}</div>
      </div>
      <KeyButton alike :unavailable="cannotForget" @press="forget">Forget recent</KeyButton>
    </div>
    <template v-if="all.length">
      <div class="row">
        <label class="field grow">
          <ShapeIcon shape="filters" />
          <input ref="textBox" v-model="text" type="search" aria-label="Filter what was opened" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Filter by a part of the name">
          <KeyHint act="filter" />
        </label>
        <KeyButton v-if="filtered" act="clearFilters" @press="clear">Show all</KeyButton>
      </div>
      <div class="row tight" role="group" aria-label="Kind">
        <KeyButton v-for="{ sort, label, count } in chips" :key="sort" alike look="chip" :current="filters.kind === sort" @press="pick({ kind: sort })">{{ label }} <span class="count">{{ number(count) }}</span></KeyButton>
      </div>
      <section v-for="{ day, name: called, its } in days" :key="day" class="stack day-of" :aria-label="called">
        <h2>{{ called }} <span class="count">{{ number(its.length) }}</span></h2>
        <div class="opened">
          <div v-for="one in its" :key="keyOf(one)" class="opened-line" :data-row="`${day} ${keyOf(one)}`">
            <RouterLink :to="wayTo(level, one)">
              <time :title="wholeMoment(one.at)" :datetime="wholeMoment(one.at)">{{ clockOf(one.at) }}</time>{{ ' ' }}<ShapeIcon :shape="iconOf(one)" />
              <span class="opened-name">{{ calledIn(one) }} <LevelDot v-if="isPersonals(one)" personal said /></span>{{ ' ' }}
              <span class="muted small">{{ wordOf(one) }}</span>
            </RouterLink>
            <KeyButton
              in-row="pin" look="icon" small class="pin-it" :class="{ 'is-pinned': pins.has(keyOf(one)) }" :label="pins.has(keyOf(one)) ? `Take the pin of ${calledIn(one)} off` : `Pin ${calledIn(one)}`"
              :unavailable="notActive(level) ?? makingOf(keyOf(one))" @press="turn(one)"
            >
              <ShapeIcon shape="pin" />
            </KeyButton>
          </div>
        </div>
      </section>
      <EmptyState v-if="!rows.length" title="Nothing opened lately has that name.">
        <span><KeyHint act="search" said /> looks through everything, opened or not.</span>
      </EmptyState>
      <p v-else class="muted small">{{ many(rows.length, 'line') }}{{ filtered ? ` of ${number(all.length)}` : '' }}. A level keeps the last {{ number(MOST) }}.</p>
    </template>
    <EmptyState v-else-if="found" title="Nothing is here yet"><span>A page stands here once it was open for two seconds.</span></EmptyState>
  </section>
</template>
