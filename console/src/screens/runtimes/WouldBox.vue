<script setup lang="ts">
// What resets or removes a runtime, or cleans up all of them: what it would do first, by its dry run.
import { computed } from 'vue'
import { humanSize } from '../../size'
import { visible } from '../../text'
import type { Calls } from '../calls/calls'
import DryRunBox from '../calls/DryRunBox.vue'
import { many, number } from '../lakes/words'
import type { Would } from './would'

const props = defineProps<{ calls: Calls; would: Would
  /** How many runs go on in it, as far as the page knows. */
  used?: number }>()
const emit = defineEmits<{ done: [] }>()
const WHEELS = 5 // are named
type Report = Record<string, unknown>
interface Item { kind: string; name: string; reason: string; bytes: number }
const sentence = (said: string) => `${said.charAt(0).toUpperCase()}${said.slice(1)}.`
const texts = (value: unknown) => (Array.isArray(value) ? value.map(String) : [])
const itemsOf = (report: Report, kind: string) => (Array.isArray(report.items) ? report.items as Item[] : []).filter((item) => item.kind === kind)
const bytesOf = (items: readonly Item[]) => humanSize(items.reduce((sum, { bytes }) => sum + bytes, 0))
const name = computed(() => ('name' in props.would ? props.would.name : ''))
const params = computed(() => ('name' in props.would ? { name: props.would.name } : {}))
const waits = computed(() => (props.used ? `${many(props.used, 'run')} in it ${props.used === 1 ? 'goes' : 'go'} on now: it waits for ${props.used === 1 ? 'that' : 'them'} for a minute, then says RUNTIME_BUSY and changes nothing.` : ''))
</script>

<template>
  <DryRunBox v-if="would.operation === 'runtimes.reset'" :calls="calls" operation="runtimes.reset" :params="params" :title="`Reset ${name}?`" keep="Keep it as it is" does="Reset" :says="`Reset ${name}`" danger @done="emit('done')">
    <p>It fetches what the package store lacks first, then deletes everything in the runtime but its runtime.toml, and builds it again from that. When the fetch fails, nothing is deleted. Its expiry starts again.</p>
    <p v-if="waits">{{ waits }}</p>
    <template #would="{ report }">
      <dl>
        <dt>Builds</dt><dd class="mono">{{ visible([...texts(report.features), ...texts(report.packages)].join(', ') || 'toft alone') }}</dd>
        <dt>Deletes</dt><dd class="mono">{{ visible(texts(report.would_delete).join(', ') || 'nothing: it is not built') }}</dd>
      </dl>
    </template>
  </DryRunBox>
  <DryRunBox v-else-if="would.operation === 'runtimes.remove'" :calls="calls" operation="runtimes.remove" :params="params" :title="`Remove ${name}?`" keep="Keep it" does="Remove" :says="`Remove ${name}`" danger @done="emit('done')">
    <p>It goes to the trash with its runtime.toml, and no call picks it any more. No button puts it back: make it again with New runtime.</p>
    <p v-if="waits">{{ waits }}</p>
    <template #would="{ report }"><p v-if="report.note">{{ visible(sentence(String(report.note))) }}</p></template>
  </DryRunBox>
  <DryRunBox
    v-else :calls="calls" operation="runtimes.gc" :params="{}" title="What a clean-up would remove" keep="Keep them" does="Remove them" says="Clean up" danger
    :nothing="(report) => (itemsOf(report, 'runtime').length + itemsOf(report, 'wheel').length ? null : 'There is nothing to remove.')" @done="emit('done')"
  >
    <p>It removes runtimes that expired, runtimes toft made that no call used for a month, runtimes of pipelines that are gone, and wheels in the package store that no runtime uses. The default runtime and those of pipelines are built again instead.</p>
    <template #would="{ report }">
      <ul class="runtime-would">
        <li v-for="item in itemsOf(report, 'runtime')" :key="item.name"><b class="mono">{{ visible(item.name) }}</b> <span>{{ visible(item.reason) }}</span> <span class="muted">{{ humanSize(item.bytes) }}</span></li>
        <li v-if="itemsOf(report, 'wheel').length">
          <b>{{ many(itemsOf(report, 'wheel').length, 'wheel') }}</b> <span class="mono small">{{ visible(itemsOf(report, 'wheel').slice(0, WHEELS).map((item) => item.name).join(', ')) }}{{ itemsOf(report, 'wheel').length > WHEELS ? ` and ${number(itemsOf(report, 'wheel').length - WHEELS)} more` : '' }}</span>
          <span class="muted">{{ bytesOf(itemsOf(report, 'wheel')) }}</span>
        </li>
      </ul>
      <p>{{ humanSize(Number(report.bytes ?? 0)) }} in all. A runtime goes to the trash, which <span class="mono">toft storage gc</span> empties; a wheel is deleted.</p>
    </template>
  </DryRunBox>
</template>
