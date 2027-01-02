<script setup lang="ts">
// Under the list of tools: the zip that is being made, and those that toft still has, each for seven days.
import { computed, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import ConfirmBox from '../../components/ConfirmBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import TimeOf from '../../components/TimeOf.vue'
import { useKey } from '../../keys'
import { notActive, pageIn } from '../../levels'
import { inRow } from '../../rows'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { deleteZip, goingIn, saveAgain, toldOf, untilDay, useZips, type Zip, zipsOf } from './zips'
import ZipGoing from './ZipGoing.vue'

const props = defineProps<{ level: string }>()
useZips(() => props.level)
const zips = computed(() => zipsOf(props.level).zips ?? [])
const going = computed(() => { const now = goingIn(props.level); return now?.step === 'begins' ? null : now })
const told = computed(() => (going.value ? `The zip of ${visible(going.value.kit)} is being made. ${toldOf(going.value)}` : ''))
const router = useRouter()
const pageOf = ({ kit }: Zip) => pageIn(props.level, 'commands', `toolkit.${kit}`)
const again = inRow('getZip')
useKey(() => 'getZip', again.press, { ...again, spare: true }) // the list above has it for its own lines
const gone = inRow('remove')
useKey(() => 'remove', gone.press, gone)
/** The id of the one that the question is about. */
const asked = ref<string | null>(null)
async function remove(zip: Zip): Promise<void> {
  asked.value = null
  await deleteZip(props.level, zip)
}
</script>

<template>
  <p class="hidden" role="status">{{ told }}</p>
  <ZipGoing v-if="going" :level="level" :going="going" />
  <section v-if="zips.length" class="card zips-kept" tabindex="-1" aria-label="Zips that toft still has" data-rows="zips">
    <div class="row"><h2 class="grow">Zips that toft still has</h2><span class="muted small">Each for 7 days, {{ humanSize(zips.reduce((all, { bytes }) => all + bytes, 0)) }} together</span></div>
    <div v-for="zip in zips" :key="zip.id" class="zip-kept" :data-row="zip.id" data-del="row">
      <RouterLink class="mono" :to="pageOf(zip)">{{ visible(zip.file) }}</RouterLink>
      <span class="muted small grow">{{ humanSize(zip.bytes) }}, made <TimeOf :at="zip.made_at" />, {{ untilDay(zip.last_day) }}</span>
      <KeyButton in-row="getZip" small :aria-label="`Save ${visible(zip.file)} again`" @press="saveAgain(level, zip, () => router.push(pageOf(zip)))">Save again</KeyButton>
      <KeyButton in-row="remove" small :aria-label="`Delete ${visible(zip.file)}`" :unavailable="notActive(level)" @press="asked = zip.id">Delete</KeyButton>
      <ConfirmBox v-if="asked === zip.id" danger :title="`Delete ${visible(zip.file)}?`" keep="Keep it" does="Delete it" @keep="asked = null" @act="remove(zip)">
        <span>toft can make it again, of the kit as it is then.</span>
      </ConfirmBox>
    </div>
  </section>
</template>
