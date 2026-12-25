<script setup lang="ts">
// The tenants of one group: what each is called, its key and its colour, its dates, how many promote
// words it has, and what can be done with it here.
import { RouterLink } from 'vue-router'
import { LEVELS } from '../../acts'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelSquare from '../../components/LevelSquare.vue'
import { dayOfMoment } from '../../days'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { toneOf } from '../../tones'
import ColourPick from './ColourPick.vue'
import type { Tenant } from './shapes'
import { calledOf, isActive, wordsOf } from './tenants'

/** `all`: of every group, as one of another has a colour too. */
const props = defineProps<{ level?: string; of: string; tenants: Tenant[]; all: Tenant[]; making: string | null }>()
const emit = defineEmits<{ archive: [Tenant]; back: [Tenant]; paint: [tenant: Tenant, colour: string] }>()
const page = ({ name }: Tenant) => pageIn(props.level ?? null, 'tenants', name)
</script>

<template>
  <div class="scroll">
    <table class="tenants">
      <thead>
        <tr>
          <th scope="col">{{ of }}</th><th scope="col">Key</th><th scope="col">Colour</th><th scope="col">Created</th>
          <th scope="col">Promote word list</th><th scope="col"><span class="hidden">What to do</span></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="one in tenants" :key="one.name" :data-tenant="one.name">
          <td>
            <span class="named">
              <LevelSquare :of="one" />
              <span :class="toneOf(one)">
                <RouterLink class="strong level-name" :to="page(one)">{{ visible(calledOf(one)) }}</RouterLink>
                <span class="mono muted under">{{ visible(one.name) }}</span>
                <span v-if="one.archived_at" class="muted under" :title="wholeMoment(one.archived_at)">archived {{ dayOfMoment(one.archived_at) }}</span>
              </span>
            </span>
          </td>
          <td><KeyHint v-if="LEVELS[one.number - 1]" class="level-key" :act="LEVELS[one.number - 1]!" said /><span v-else class="muted small">none: Ctrl+K</span></td>
          <td>
            <span v-if="one.personal" class="muted small">always this one</span>
            <ColourPick v-else-if="level" :tenant="one" :tenants="all" :unavailable="making" @pick="emit('paint', one, $event)" />
            <span v-else class="row tight"><LevelSquare :of="one" plain />{{ visible(one.colour ?? '') }}</span>
          </td>
          <td :title="wholeMoment(one.created_at)">{{ startedAt(one.created_at) }}</td>
          <td><span :class="{ lacking: !one.personal && !one.word_count }">{{ wordsOf(one) }}</span></td>
          <td>
            <div class="row tight end">
              <RouterLink class="button small" :to="page(one)" :aria-label="`Settings of ${visible(calledOf(one))}`">Settings</RouterLink>
              <template v-if="level && !one.personal">
                <KeyButton v-if="isActive(one)" alike small look="danger" :unavailable="making" @press="emit('archive', one)">
                  Archive <span class="hidden">{{ visible(calledOf(one)) }}</span>
                </KeyButton>
                <KeyButton v-else alike small :unavailable="making" @press="emit('back', one)">
                  Bring back <span class="hidden">{{ visible(calledOf(one)) }}</span>
                </KeyButton>
              </template>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
