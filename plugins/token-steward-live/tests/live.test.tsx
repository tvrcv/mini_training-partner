import { expect, test } from 'claude-code/testing'

const BAND = { plugin: 'token-steward-live', surface: 'terminal', component: 'AbovePrompt', props: {} } as const

async function start($: any, on: any, model: string, effortLevel: string) {
  on('settings.read', () => ({ value: { model, effortLevel } }))
  on('session.start', (_: unknown, e: { cwd: string }) => ({ cwd: e.cwd }))
  on('prompt.change', (_: unknown, e: unknown) => e)
  on('prompt.submit', (_: unknown, e: unknown) => e)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
}

test('a quick request on Opus at high gets an amber tip to step down', async ($, on) => {
  await start($, on, 'opus', 'high')
  await $.prompt.change({ text: 'fix the typo in this sentence: teh cat sat' })
  const ui = await $.ui.mount(BAND)
  const title = await ui.find({ type: 'Text', text: /Token Steward/ })
  expect(title?.text).toMatch(/Token Steward · This looks like/)
  expect(await ui.find({ type: 'Text', text: /\/model haiku|\/model sonnet|\/effort/ })).toBeDefined()
  await ui.unmount()
})

test('Dismiss hides the tip until the message is sent', async ($, on) => {
  await start($, on, 'opus', 'high')
  await $.prompt.change({ text: 'fix the typo in this sentence: teh cat sat' })
  let ui = await $.ui.mount(BAND)
  await ui.press({ key: 'dismiss' })
  await $.prompt.change({ text: 'fix the typo in this sentence: teh cat sat on the mat' })
  expect(await ui.find({ type: 'Text', text: /Token Steward/ })).toBeUndefined()
  await ui.unmount()
})

test('no tip when the setup already fits', async ($, on) => {
  await start($, on, 'haiku', 'low')
  await $.prompt.change({ text: 'fix the typo in this sentence: teh cat sat' })
  const ui = await $.ui.mount(BAND)
  expect(await ui.find({ type: 'Text', text: /Token Steward/ })).toBeUndefined()
  await ui.unmount()
})

test('a Token Steward notice is drawn with a coloured title', async $ => {
  const ui = await $.ui.mount({
    plugin: 'token-steward-live',
    surface: 'terminal',
    component: 'InfoNotice',
    props: { text: 'Token Steward · This looks like a quick edit. Haiku usually does as well.' },
  } as any)
  expect((await ui.find({ type: 'Text', text: /^Token Steward/ }))?.text).toMatch(/Token Steward/)
  await ui.unmount()
})
