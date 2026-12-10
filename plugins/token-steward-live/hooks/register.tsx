// Token Steward Live: right-sizing tips while you type in Claude Code, in a coloured row above
// the prompt box, and Token Steward's own notices drawn in colour so they stand out.
import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import { resolveModel, tipFor } from './logic'

const draft = atom({ plugin: 'token-steward-live', key: 'draft' } as const, '')
// The tip the person dismissed for this message; sending it brings tips back.
const dismissed = atom({ plugin: 'token-steward-live', key: 'dismissed' } as const, '')
const setup = atom({ plugin: 'token-steward-live', key: 'setup' } as const, { model: '', effort: '' })

const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max']

export const register: Register = on => {
  // Where we start: the person's settings, until a turn or a /model, /effort says otherwise.
  on('session.start', async ($, e, next) => {
    try {
      const s = (await $.settings.read()) as { model?: string; effortLevel?: string }
      await update($, setup, cur => ({
        model: cur.model || resolveModel(s.model) || '',
        effort: cur.effort || (s.effortLevel && EFFORTS.includes(s.effortLevel) ? s.effortLevel : ''),
      }))
    } catch {
      // No settings to read: the first turn tells us.
    }
    return next(e)
  })

  // Each request Claude sends names the model and effort it ran on.
  on('turn.step', async function* ($, e, next) {
    const model = resolveModel(e.model)
    const effort = typeof e.effort === 'string' ? e.effort : ''
    if (model) await update($, setup, cur => ({ model, effort: effort || cur.effort }))
    return yield* next(e)
  })

  // A switch takes effect for what follows, so follow it straight away.
  on('command.run', async ($, e, next) => {
    const arg = (e.args || '').trim().toLowerCase().split(/\s+/)[0] ?? ''
    const picked = e.command === 'model' ? resolveModel(arg) : undefined
    if (picked) {
      await update($, setup, cur => ({ ...cur, model: picked }))
    } else if (e.command === 'effort' && EFFORTS.includes(arg)) {
      await update($, setup, cur => ({ ...cur, effort: arg }))
    }
    return next(e)
  })

  // The draft as typed, so the row above the prompt can react before anything is sent.
  on('prompt.edit', async ($, e, next) => {
    const text = e.text.slice(0, e.start) + e.inputText + e.text.slice(e.end)
    await update($, draft, () => text)
    return next(e)
  })
  on('prompt.change', async ($, e, next) => {
    await update($, draft, () => e.text)
    return next(e)
  })
  on('prompt.submit', async ($, e, next) => {
    await update($, draft, () => '')
    await update($, dismissed, () => '')
    return next(e)
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const text = await read($, draft)
    const { model, effort } = await read($, setup)
    const tip = text.trim() ? tipFor(text, model || null, effort || null) : null
    if (!tip || tip.title === (await read($, dismissed)) || e.props.hasSurvey) return next(e)

    const { Box, Text, Button } = $.ui.resolve(e)
    const tone = tip.kind === 'down' ? 'warning' : 'suggestion'
    return (
      <Box borderStyle="round" borderColor={tone} paddingX={1} flexDirection="column">
        <Text color={tone} bold>
          Token Steward · {tip.title}
        </Text>
        <Text>{tip.body}</Text>
        <Box>
          <Text dimColor>To switch first: {tip.steps.join(' then ')}. Or just send. </Text>
          <Button key="dismiss" label="Dismiss" onPress={() => update($, dismissed, () => tip.title)} />
        </Box>
      </Box>
    )
  })

  // Token Steward's own notices (tips after sending, thank-yous, milestones) in colour.
  on('ui.render', { component: 'InfoNotice' }, ($, e, next) => {
    const i = e.props.text.indexOf('Token Steward ·')
    if (i < 0) return next(e)
    const message = e.props.text.slice(i + 'Token Steward ·'.length).trim()
    const isThanks = /thank|milestone/i.test(message)
    const { Box, Text } = $.ui.resolve(e)
    return (
      <Box borderStyle="round" borderColor={isThanks ? 'success' : 'warning'} paddingX={1}>
        <Text>
          <Text color={isThanks ? 'success' : 'warning'} bold>
            Token Steward ·{' '}
          </Text>
          {message}
        </Text>
      </Box>
    )
  })
}
