<script setup lang="ts">
// Add a profile, or change one (`was`): what each platform asks for is in its own words. The secret
// goes in and never comes back: it is typed hidden, sent with what it is for, and kept nowhere else.
// A change replaces what the profile has, and toft keeps no copy of that, so it asks first.
import { computed, nextTick, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { Failure, failureOf, get, post } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import { copyText } from '../../copy'
import { useForm } from '../../forms'
import { labelOf } from '../../levels'
import { awayFrom, NAMES_NOTHING, tell } from '../../notices'
import { visible } from '../../text'
import HiddenInput from '../search/HiddenInput.vue'
import FieldBox from './FieldBox.vue'
import type { Changed, Forms, OneProfile, Profile } from './shapes'
import { given, missing, opened, type Part, partOf, settingsOf, type Wrong } from './typed'
import { inVault } from './vault'
import { isProd, PROD, things } from './words'

const props = defineProps<{
  level: string
  forms: Forms
  /** The one that is changed, as the page has it by now. */
  was?: Profile | null
  /** Has the page look again what it is by now, as it is asked about. */
  look?: () => Promise<unknown>
  /** One that was archived, to add again as it was. */
  like?: Profile | null
  /** The secret's field has the keyboard: it is what the form was opened for. */
  secret?: boolean
  /** How many things of the level name the one that is changed, when the page knows. */
  named?: number
  /** Sends it, and says so; what it gives is why it was not done. */
  keep: (given: object, was: Profile | null, over?: string) => Promise<Changed | Failure>
  /** Told of one that its reader waited for, once this is gone, and whether it is a new one. */
  kept: (what: Changed, added: boolean) => unknown
}>()
const emit = defineEmits<{ cancel: [] }>()
const name = computed(() => visible(labelOf(props.level)))
const was = computed(() => props.was ?? null)
const called = visible(props.was?.name ?? '')

const start = props.was ?? props.like ?? null
const formOf = (platform: string) => props.forms.platforms.find((one) => one.name === platform)
const kept = useForm({
  level: props.level, form: props.was ? 'vault.edit' : 'vault.add', of: start?.name ?? '', name: props.was ? `the profile ${called}` : 'a new profile',
  begins: () => { const from = props.was ?? start; return opened(from, formOf(from?.platform ?? '')) }, groups: ['settings'], typesOn: !!props.was, close: () => { emit('cancel') },
})
const typed = kept.now
const form = computed(() => formOf(typed.platform))
const platforms = computed(() => [
  ...props.forms.platforms.filter(({ module }) => module !== 'toolkit'), ...props.forms.platforms.filter(({ module }) => module === 'toolkit'),
])
const TAGS = [...new Set(['dev', PROD, ...(start?.environment ? [start.environment] : [])])]
const CLASSES = ['public', 'internal', 'confidential', 'restricted']
const byTag = computed(() => props.forms.classification_by_environment[typed.tag] ?? 'internal')
const tagHelp = computed(() => (typed.tag === PROD
  ? 'Production: only a session opened in prod can use it.'
  : typed.tag ? `Only a session opened in ${typed.tag} can use it.` : 'Its environment. With none, every session can use it.'))
const prod = computed(() => typed.tag === PROD || (!!was.value && isProd(was.value)))
const WIDE = ['dsn', 'path', 'base_url', 'fingerprint']
const more = computed(() => form.value?.form.more ?? [])
const moreHelp = computed(() => {
  const others = more.value.map((one) => (one.help ? `${one.name}: ${one.help}` : `${one.name}.`)).join(' ')
  return `Plain text that anyone at this console can read, so never a password.${others ? ` It takes ${others}` : ''}`
})
const hasOne = computed(() => was.value?.secret === 'set')

// -- what is wrong ----------------------------------------------------------------------------

const wrong = shallowRef<Wrong | null>(null)
const box = useTemplateRef('box')
const wrongAt = (at: Part) => (wrong.value?.at === at ? wrong.value : null)
async function show(what: Wrong): Promise<void> {
  wrong.value = what
  await nextTick()
  box.value?.querySelector<HTMLElement>('.vault-field.wrong :is(input, select, textarea)')?.focus()
}
/** Why it was not done shows at the field that it is about, or below them all. */
const refusedAt = computed(() => (kept.refused ? partOf(kept.refused, form.value) : undefined))
watch(() => kept.refused, (why) => {
  if (why && refusedAt.value) void show({ at: refusedAt.value, message: why.message, hint: why.hint ?? '' })
}, { immediate: true })
function forget(): void {
  wrong.value = null
  kept.refused = null
}

// -- sending it -------------------------------------------------------------------------------

const lacks = computed(() => missing(typed, form.value, was.value))
const cannot = computed(() => {
  if (kept.going) return 'It is on its way'
  if (!typed.name.trim()) return 'Give it a name first'
  if (!typed.platform) return 'Pick its platform first'
  return lacks.value ? `Give its ${lacks.value} first` : null
})
/** What changes, while it is asked about. */
const asks = shallowRef<Record<string, unknown> | null>(null)
const replaced = computed(() => [
  ...(asks.value?.settings ? ['its settings'] : []), ...(asks.value?.secret && hasOne.value ? ['the secret it has now'] : []),
].join(' and ') || 'what it has now')
/** What another page or a terminal changed since, that this is typed over. */
const over = computed(() => kept.newer.filter(({ field }) => field !== 'secret').map(({ field, there }) =>
  `its ${{ more: 'settings' }[field] ?? field.replace('settings.', '')} was ${there ? `“${visible(String(there))}”` : 'empty'}`).join(' and '))
const naming = ref<number | null>(props.named ?? null)
async function press(): Promise<void> {
  if (cannot.value) return
  forget()
  const { settings, wrong: bad } = settingsOf(typed, form.value)
  if (bad) return show(bad)
  const [one, what] = [was.value, given(typed, settings, was.value, form.value)]
  if (!one) return send(what)
  if (!Object.keys(what).length) {
    tell(`Nothing was changed in ${called}`, { on: awayFrom(props.level, 'nothing was changed in a profile.') })
    kept.forget()
    return emit('cancel')
  }
  asks.value = what
  void props.look?.()
  if (!prod.value || naming.value !== null) return
  try {
    naming.value = (await get<OneProfile>(inVault(props.level, 'profile', one.name))).total
  } catch { // the question stands without it: what it asks is true of any profile
    naming.value = null
  }
}
async function send(what: Record<string, unknown>): Promise<void> {
  asks.value = null
  const [one, changedSince] = [was.value, over.value]
  let said: Changed | undefined
  const isWaited = await kept.send(async () => {
    const answer = await props.keep(what, one, changedSince)
    if (answer instanceof Failure) return answer
    said = answer
    return true
  }, { what: one ? called : visible(typed.name.trim()), done: one ? 'changed' : 'added' })
  if (isWaited && said) props.kept(said, !one)
  else if (one && said) void props.look?.() // it was typed on: the page says what was saved
}

// -- as a command -----------------------------------------------------------------------------

const USAGE = props.was ? `vault edit ${called} --settings NAME=VALUE --secret -` : 'vault add NAME --platform PLATFORM --settings NAME=VALUE --secret -'
/** What is filled in, but for the secret itself. */
const now = computed(() => JSON.stringify({ ...typed, secret: !!typed.secret }))
const made = shallowRef<{ of: string; command: string } | null>(null)
const copying = ref(false)
async function copy(): Promise<void> {
  if (copying.value) return
  forget()
  const { settings, wrong: bad } = settingsOf(typed, form.value)
  if (bad) return show(bad)
  const of = now.value
  const { secret, ...open } = given(typed, settings, was.value, form.value) // the secret stays here: only that there is one is said
  copying.value = true
  try {
    const { command, lacks: left, folder } = await post<{ command: string; lacks: string[]; folder: boolean }>(
      inVault(props.level, 'command'), { ...open, ...(was.value ? { name: was.value.name, edits: true } : {}), has_secret: !!secret },
    )
    await copyText(command, 'the command', `Here it is, to select: ${command}`, props.level)
    made.value = { of, command }
    tell('Copied the command', { on: NAMES_NOTHING, hint: [
      `Paste it in bash or PowerShell${folder ? ', in the folder you started the console in' : ''}.`,
      ...(left.length ? [`Type the ${left.join(' and the ')} where it says so.`] : []),
      ...(secret ? ['It asks for the secret, typed hidden.'] : []),
    ].join(' ') })
  } catch (error) {
    kept.refused = failureOf(error)
  } finally {
    copying.value = false
  }
}

onMounted(() => { if (props.secret) box.value?.querySelector<HTMLElement>('input[type=password]')?.focus() }) // after the box, which gives it to the first
</script>

<template>
  <FormBox class="of-profile" :title="was ? `Edit ${called}` : `Add a profile to ${name}`" @cancel="emit('cancel')">
    <p v-if="prod" class="vault-bar"><b>PRODUCTION</b> {{ was ? 'You are changing a production profile' : 'This will be a production profile' }}</p>
    <p class="muted">{{ was ? 'What you give takes the place of what the profile has now.' : 'Where a system is and who logs in. Nothing is connected to yet: test it after.' }}</p>
    <KeptHere :form="kept" />
    <div ref="box" class="vault-fields">
      <template v-if="!was">
        <FieldBox v-slot="field" name="name" required help="What you will call it by." :wrong="wrongAt('name')">
          <input :id="field.id" v-model="typed.name" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere" autocapitalize="none" spellcheck="false" placeholder="for example erp-prod" :aria-describedby="field.described" :aria-invalid="field.invalid">
        </FieldBox>
        <FieldBox v-slot="field" name="platform" required help="What kind of system it is." :wrong="wrongAt('platform')">
          <select :id="field.id" v-model="typed.platform" :aria-describedby="field.described" :aria-invalid="field.invalid">
            <option value="" disabled>Pick one</option>
            <option v-for="one in platforms" :key="one.name" :value="one.name">{{ visible(one.name) }}{{ one.module === 'toolkit' ? ' (a kit)' : '' }}</option>
            <option v-if="typed.platform && !form" :value="typed.platform">{{ visible(typed.platform) }} (not here any more)</option>
          </select>
        </FieldBox>
      </template>
      <FieldBox v-slot="field" name="tag" :help="tagHelp" :wrong="wrongAt('tag')">
        <select :id="field.id" v-model="typed.tag" :aria-describedby="field.described" :aria-invalid="field.invalid">
          <option value="">none</option>
          <option v-for="tag in TAGS" :key="tag" :value="tag">{{ visible(tag) }}</option>
        </select>
      </FieldBox>
      <FieldBox v-slot="field" name="classification" help="What its data is treated as from the first row." :wrong="wrongAt('classification')">
        <select :id="field.id" v-model="typed.classification" :aria-describedby="field.described" :aria-invalid="field.invalid">
          <option v-if="!was" value="">{{ visible(byTag) }} (default)</option>
          <option v-for="one in CLASSES" :key="one" :value="one">{{ one }}</option>
        </select>
      </FieldBox>
      <template v-if="typed.platform">
        <FieldBox
          v-for="one in form?.form.settings ?? []" :key="one.name" v-slot="field" :name="one.name" :required="one.required" :help="one.help"
          :wide="WIDE.includes(one.name)" :wrong="wrongAt(`settings.${one.name}`)"
        >
          <input
            :id="field.id" v-model="typed.settings[one.name]" type="text" autocomplete="one-time-code" form="nowhere" autocapitalize="none" spellcheck="false"
            :placeholder="one.example ? `for example ${visible(one.example)}` : ''" :aria-describedby="field.described" :aria-invalid="field.invalid"
          >
        </FieldBox>
        <FieldBox v-slot="field" name="settings" kind="more, one NAME=VALUE a line" wide :help="moreHelp" :wrong="wrongAt('more')">
          <textarea :id="field.id" v-model="typed.more" rows="2" autocomplete="one-time-code" form="nowhere" autocapitalize="none" spellcheck="false" :aria-describedby="field.described" :aria-invalid="field.invalid" />
        </FieldBox>
        <FieldBox
          v-if="form?.form.secret !== null" v-slot="field" name="secret" kind="kept in the OS keyring" wide :wrong="wrongAt('secret')"
          :help="`For this platform it is ${form?.form.secret ?? 'a password, a key or a token'}. Nothing you type shows, and it can’t be read back here.`"
        >
          <HiddenInput
            :id="field.id" field="secret" :value="typed.secret" label="secret" :described-by="field.described" :invalid="field.invalid" :kept="hasOne ? 'set, and kept as it is' : undefined"
            :placeholder="hasOne ? 'leave empty to keep the one it has' : 'type or paste it: nothing will show'" @set="typed.secret = $event"
          />
        </FieldBox>
      </template>
    </div>
    <ErrorBox v-if="kept.refused && !refusedAt" :issue="kept.refused" />
    <div class="command">
      <code class="grow">{{ visible(made?.of === now ? made.command : `toft ${USAGE}`) }}</code>
      <KeyButton act="copyCall" small :unavailable="copying ? 'It is being copied' : null" @press="copy">Copy as command</KeyButton>
    </div>
    <div class="row ends">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="cannot" @press="press">{{ was ? 'Save' : 'Add it' }}</KeyButton>
    </div>
    <ConfirmBox v-if="asks && was" over :danger="prod" :title="`Save the changes to ${called}?`" keep="Back to the form" :does="prod ? 'Change production' : 'Save'" :by="prod ? 'yes' : 'confirm'" @keep="asks = null" @act="asks && send(asks)">
      <p v-if="prod" class="vault-bar"><b>PRODUCTION</b> <span class="mono">{{ called }}</span></p>
      <p v-if="over" role="alert"><b>It was changed since you began:</b> {{ over }}.</p>
      <p>What you gave replaces {{ replaced }}. toft keeps no copy of what it replaces, so this has no Undo.</p>
      <p v-if="prod && naming">{{ things(naming) }} in {{ name }} {{ naming === 1 ? 'names' : 'name' }} this profile, and will log in with what you gave from the next run on.</p>
    </ConfirmBox>
  </FormBox>
</template>
