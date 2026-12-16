import { render } from '@testing-library/svelte'
import { expect, test } from 'vitest'
import App from './App.svelte'

test('App renders', () => {
  const { container } = render(App)
  expect(container.firstChild).not.toBeNull()
})
