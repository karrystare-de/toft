<script setup lang="ts">
// The artifact that is picked in the graph: what it is, its links in the picture, the way to its
// page and to a graph of its neighbours alone.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import StagePill from '../../components/StagePill.vue'
import StatusPill from '../../components/StatusPill.vue'
import GraphSign from '../../graph/GraphSign.vue'
import { calledOf, isRound, nameOf } from '../../graph/look'
import { type GraphLink, type GraphNode, otherEnd } from '../../graph/shapes'
import { labelOf, pageIn } from '../../levels'
import { visible } from '../../text'
import { openIn } from '../artifacts/address'

const props = defineProps<{
  level: string
  node: GraphNode
  nodes: readonly GraphNode[]
  links: readonly GraphLink[]
  /** Whether the graph is of its neighbours alone now. */
  alone: boolean
  /** Whether some artifacts or links are not in the graph, which was cut. */
  cut: boolean
}>()
const emit = defineEmits<{ pick: [id: string]; alone: []; clear: [] }>()

const personal = computed(() => props.node.id.startsWith('personal:'))
const byId = computed(() => new Map(props.nodes.map((node) => [node.id, node])))
const RUN = 'run:'
const its = computed(() => props.links.flatMap((link) => {
  const other = otherEnd(link, props.node.id)
  if (other === null) return []
  return [{ id: link.id, type: link.type, out: link.source === props.node.id, other, node: byId.value.get(other) }]
}))
</script>

<template>
  <div class="named">
    <GraphSign :kind="calledOf(node)" :round="isRound(node)" />
    <span class="muted">
      {{ visible(calledOf(node)) }} · {{ personal ? 'Personal' : visible(labelOf(level)) }}<template v-if="personal"> · read-only here</template>
    </span>
  </div>
  <div class="named"><LevelDot :personal="personal || level === 'personal'" :read-only="personal" /><b class="picked-name">{{ nameOf(node) }}</b></div>
  <div v-if="node.stage || node.status !== 'active' || node.tags.length" class="row tight">
    <StatusPill v-if="node.status !== 'active'" :status="node.status" />
    <StagePill v-if="node.stage" :stage="node.stage" />
    <span v-for="tag in node.tags" :key="tag" class="tag">#{{ visible(tag) }}</span>
  </div>
  <div class="row tight">
    <RouterLink class="button main" :to="openIn(level, node)">Open its page</RouterLink>
    <KeyButton v-if="!alone" act="neighbours" @press="emit('alone')">Only its neighbours</KeyButton>
    <KeyButton act="pickNone" @press="emit('clear')">Let it go</KeyButton>
  </div>
  <div class="choices-name bare">{{ its.length }} link{{ its.length === 1 ? '' : 's' }} in this graph</div>
  <ul v-if="its.length" class="graph-links">
    <li v-for="link in its" :key="link.id">
      <GraphSign :link="link.type" />
      <span class="grow">
        <span class="muted small">{{ link.out ? `${visible(link.type)} →` : `← ${visible(link.type)}` }}</span>
        <KeyButton v-if="link.node" alike look="bare" @press="emit('pick', link.other)">{{ nameOf(link.node) }}</KeyButton>
        <RouterLink v-else-if="link.other.startsWith(RUN)" :to="pageIn(level, 'runs', link.other.slice(RUN.length))">the run {{ link.other.slice(-6) }}</RouterLink>
        <span v-else>a run in Personal</span>
      </span>
    </li>
  </ul>
  <p v-else class="muted small">Nothing in this graph is linked to it.</p>
  <p v-if="cut" class="muted small">This graph does not have every link: its page does.</p>
</template>
