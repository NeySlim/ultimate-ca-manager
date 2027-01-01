import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'

export default [
  { ignores: ['dist/**', 'node_modules/**', 'coverage/**'] },
  // Test files — allow globals (vitest/jest)
  {
    files: ['**/*.test.{js,jsx}', '**/test/**/*.{js,jsx}', '**/__tests__/**/*.{js,jsx}'],
    languageOptions: {
      globals: {
        ...globals.browser,
        ...globals.es2021,
        ...globals.node,
        global: 'writable',
        vi: 'readonly',
        describe: 'readonly',
        it: 'readonly',
        expect: 'readonly',
        beforeEach: 'readonly',
        afterEach: 'readonly',
        beforeAll: 'readonly',
        afterAll: 'readonly',
      },
    },
  },
  {
    files: ['**/*.{js,jsx}'],
    languageOptions: {
      ecmaVersion: 2022,
      globals: {
        ...globals.browser,
        ...globals.es2021,
        __APP_VERSION__: 'readonly',
      },
      parserOptions: {
        ecmaFeatures: { jsx: true },
        sourceType: 'module',
      },
    },
    plugins: {
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
    },
    rules: {
      // React hooks — catches stale closures & missing deps
      ...reactHooks.configs.recommended.rules,

      // React Compiler rules of react-hooks 7: the interface does not use the compiler,
      // and the patterns they report are sound without it. Each one is off for its own reason:
      // loading data from an effect sets state there by design (a fetch, a reset on a prop change)
      'react-hooks/set-state-in-effect': 'off',
      // the latest-value ref written during render is how callbacks read current props without re-subscribing,
      // and refs that are read during render
      'react-hooks/refs': 'off',
      // a function declared below the effect that calls it, a ref assigned in a ref callback (both run after
      // render), and objects written during render
      'react-hooks/immutability': 'off',
      // Date.now() in render draws a relative time that is meant to move at each render
      'react-hooks/purity': 'off',
      // JSON.stringify in a dependency list compares a filter array by value on purpose
      'react-hooks/use-memo': 'off',
      // reports only that the compiler would skip a component, which nothing compiles
      'react-hooks/preserve-manual-memoization': 'off',

      // React refresh — warns on non-component exports
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],

      // Catch real bugs
      'no-undef': 'error',
      'no-unused-vars': ['warn', {
        argsIgnorePattern: '^_',
        varsIgnorePattern: '^_',
        destructuredArrayIgnorePattern: '^_',
      }],
      'no-constant-condition': 'warn',
      'no-debugger': 'error',
      'no-duplicate-case': 'error',
      'no-empty': ['warn', { allowEmptyCatch: true }],
      'no-unreachable': 'error',
      'eqeqeq': ['warn', 'smart'],

      // Off — too noisy for existing codebase
      'no-prototype-builtins': 'off',
    },
  },
  // One copy path (useClipboard): a write beside it does not give up the key still awaited, which then replaces it
  {
    files: ['src/**/*.{js,jsx}'],
    ignores: ['src/hooks/useClipboard.js', '**/*.test.{js,jsx}', '**/__tests__/**'],
    rules: {
      'no-restricted-syntax': ['error',
        ...[
          ':matches(MemberExpression[property.name="clipboard"], MemberExpression[property.value="clipboard"]):matches([object.name="navigator"], [object.property.name="navigator"])',
          'VariableDeclarator:matches([init.name="navigator"], [init.property.name="navigator"]) > ObjectPattern > Property[key.name="clipboard"]',
          'CallExpression[callee.property.name="execCommand"][arguments.0.value=/^(copy|cut)$/i]',
        ].map((selector) => ({ selector, message: 'Copy with useClipboard (src/hooks/useClipboard.js), the one copy path.' })),
      ],
    },
  },
  // A test probe stores what a hook returns in a variable of the test file: that is its purpose
  {
    files: ['**/*.test.{js,jsx}', '**/test/**/*.{js,jsx}', '**/__tests__/**/*.{js,jsx}'],
    rules: { 'react-hooks/globals': 'off' },
  },
]
