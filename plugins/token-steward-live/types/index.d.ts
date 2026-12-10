export type Setup = { model: string; effort: string }

declare module 'claude-code' {
  interface PluginState {
    'token-steward-live': { draft: string; dismissed: string; setup: Setup }
  }
}
