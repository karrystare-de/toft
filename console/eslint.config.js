import vue from 'eslint-plugin-vue'
import ts from 'typescript-eslint'

export default ts.config(
  { ignores: ['node_modules/'] },
  ...ts.configs.strict,
  ...vue.configs['flat/recommended'],
  { files: ['**/*.vue'], languageOptions: { parserOptions: { parser: ts.parser } } },
  {
    rules: {
      // what a run stores is another program's text: it is shown, never made into a page
      'vue/no-v-html': 'error',
      'no-restricted-properties': [
        'error',
        ...['innerHTML', 'outerHTML', 'insertAdjacentHTML', 'write'].map((property) => ({
          property,
          message: 'Show text as text (textContent, {{ }}).',
        })),
      ],
      'no-restricted-syntax': [
        'error',
        {
          selector: 'TemplateElement[value.raw=/^\\/(l|global)\\//]',
          message: 'Use pageIn(level, ...): it encodes each part of a page’s address.',
        },
      ],
      'no-eval': 'error',
      // the page's Content-Security-Policy refuses a style attribute in the markup
      'vue/no-static-inline-styles': 'error',
      // every button says its key: KeyButton is the one that makes a <button>
      'vue/no-restricted-html-elements': [
        'error',
        { element: 'button', message: 'Use KeyButton: every button has a key and shows it.' },
      ],
      'vue/multi-word-component-names': 'off',
      'vue/require-default-prop': 'off', // its type says that it may be left out
      // layout is left to the writer
      'vue/max-attributes-per-line': 'off',
      'vue/singleline-html-element-content-newline': 'off',
      'vue/html-self-closing': 'off',
      'vue/html-closing-bracket-newline': 'off',
      'vue/html-indent': 'off',
      'vue/first-attribute-linebreak': 'off',
      'vue/multiline-html-element-content-newline': 'off',
    },
  },
  { files: ['src/levels.ts', 'src/router.ts', 'tests/**'], rules: { 'no-restricted-syntax': 'off' } },
  { files: ['src/components/KeyButton.vue'], rules: { 'vue/no-restricted-html-elements': 'off' } },
)
