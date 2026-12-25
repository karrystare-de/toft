<script setup lang="ts">
// A tenant's colour, and under its button those there are: each with the tenant's letter on it, as its
// tab has it, its name, and who has it. One that another tenant has is swapped with it.
import { ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelSquare from '../../components/LevelSquare.vue'
import PopList from '../../components/PopList.vue'
import KeyHint from '../../components/KeyHint.vue'
import { labelOf } from '../../levels'
import { visible } from '../../text'
import { COLOURS } from '../../tones'
import type { Tenant } from './shapes'
import { calledOf } from './tenants'

const props = defineProps<{ tenant: Tenant; tenants: readonly Tenant[]; unavailable: string | null }>()
const emit = defineEmits<{ pick: [colour: string] }>()
const open = ref(false)
const button = useTemplateRef('button')
function close(back: boolean): void {
  open.value = false
  if (back) button.value?.focus()
}
function pick(colour: string): void {
  close(true)
  if (colour !== props.tenant.colour) emit('pick', colour)
}
const letter = () => labelOf(props.tenant.name).charAt(0).toUpperCase()
const others = (colour: string): string => props.tenants.filter((one) => one.colour === colour && one.name !== props.tenant.name).map(({ name }) => visible(name)).join(', ')
</script>

<template>
  <div class="pop">
    <KeyButton ref="button" alike small class="colour-button" :aria-expanded="open" :unavailable="unavailable" @press="open = !open">
      <LevelSquare :of="tenant" plain /><span class="hidden">Colour of {{ visible(calledOf(tenant)) }}: </span>{{ visible(tenant.colour ?? '') }}<span aria-hidden="true">▾</span>
    </KeyButton>
    <PopList v-if="open" class="colour-pop" role="radiogroup" :across="4" :name="`Colour of ${visible(calledOf(tenant))}`" @close="close">
      <div class="colour-grid">
        <KeyButton
          v-for="colour in COLOURS" :key="colour" alike look="bare" class="colour-pick" :class="`tone-${colour}`"
          role="radio" :aria-checked="colour === tenant.colour" :tabindex="colour === tenant.colour ? 0 : -1" @press="pick(colour)"
        >
          <span class="colour-show" aria-hidden="true">{{ letter() }}</span><span>{{ colour }}</span>{{ ' ' }}<span class="muted small">{{ others(colour) }}</span>
        </KeyButton>
      </div>
      <p class="pop-note"><KeyHint keys="ArrowLeft" /> <KeyHint keys="ArrowRight" /> and <KeyHint keys="Enter" />. A colour that another tenant has: the two swap.</p>
    </PopList>
  </div>
</template>
