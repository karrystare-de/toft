// The page that the README shows, for who writes another: it has all that it uses.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, it } from 'vitest'

it('has every component and function of its sample imported', () => {
  const readme = readFileSync(join(__dirname, '../README.md'), 'utf-8').replaceAll('\r\n', '\n')
  const [, script = '', template = ''] = /```vue\n\s*<script setup lang="ts">\n([^]*?)<\/script>([^]*?)```/.exec(readme) ?? []
  const imported = [...script.matchAll(/import (?:\{ ([^}]*) \}|(\w+)) from/g)].flatMap(([, several, one]) => one ?? several?.split(', ') ?? [])
  const used = [...new Set([...template.matchAll(/<([A-Z]\w+)/g), ...`${script}${template}`.matchAll(/(?<![.\w])([a-z]\w+)(?=[(<][^]*?)/g)].map(([, name]) => name ?? ''))]
  const own = [...script.matchAll(/const (?:\{ ([^}]*) \}|(\w+)) =/g)].flatMap(([, several, one]) => one ?? several?.split(', ') ?? [])
  expect(used).toContain('PageTitle')
  expect(used.filter((name) => !imported.includes(name) && !own.includes(name) && !/^(define|import|const)/.test(name))).toEqual([])
})
