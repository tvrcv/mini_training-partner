// Token Steward's tip logic, ported from the plugin (scripts/steward/classifier.py and the
// extension's core.js) so a tip can be worked out while the person types. Pure functions only.
import { RULES } from './rules'

type Case = { id: string; name: string; tier: number; effort: string; pattern: string }
export type Tip = { kind: 'down' | 'up'; title: string; body: string; steps: string[] }

const cache = new Map<string, RegExp>()
const rx = (p: string) => {
  let r = cache.get(p)
  if (!r) {
    r = new RegExp(p, 'im')
    cache.set(p, r)
  }
  return r
}

const CODE_FENCE = /```/g
const FILE_REF = /(@[\w./-]+|\b[\w-]+\.(py|ts|tsx|js|java|go|rs|sql|ipynb|xlsx|pptx|docx|csv)\b)/gi

export function classify(prompt: string): { taskClass: string; matched: string[] } {
  const c = RULES.classifier
  const text = (prompt || '').trim()
  const words = text ? text.split(/\s+/).length : 0
  let score = 0
  const matched: string[] = []
  for (const s of c.signals) {
    if (rx(s.pattern).test(text)) {
      score += s.weight
      matched.push(s.name)
    }
  }
  const has = (sign: number) => c.signals.some(s => Math.sign(s.weight) === sign && matched.includes(s.name))
  const heavy = has(1)
  const light = has(-1)
  if (words <= c.short_prompt_words && !heavy) score -= 1
  else if (words >= c.long_prompt_words) {
    score += 2
    matched.push('long, detailed brief')
  }
  const fences = Math.floor((text.match(CODE_FENCE) || []).length / 2)
  const files = new Set(text.match(FILE_REF) || []).size
  if (fences >= 2 || files >= 4) {
    score += 2
    matched.push('multiple files / code blocks')
  }
  if (text.startsWith('/') || (words <= 3 && !matched.length)) return { taskClass: 'continuation', matched }
  let taskClass = 'general'
  if (score >= c.complex_min_score) taskClass = 'complex'
  else if (light && score <= c.trivial_max_score) taskClass = 'trivial'
  else if (light && score <= c.routine_max_score) taskClass = 'routine'
  return { taskClass, matched }
}

export function matchUseCase(prompt: string): Case | null {
  const text = (prompt || '').trim()
  for (const c of RULES.use_cases.list as readonly Case[]) if (rx(c.pattern).test(text)) return c
  return null
}

type Pricing = Record<string, { label: string; tier: number; input: number; output: number; cache_read: number }>
const PRICING = RULES.pricing as unknown as Pricing

/** Resolve "claude-opus-5-5[1m]", "opus", "Opus 5.5" to a pricing key. */
export function resolveModel(name: string | undefined | null): string | null {
  if (!name) return null
  let n = String(name).trim().toLowerCase().replace(/\[.*?\]$/, '')
  const aliases = RULES.aliases as Record<string, string>
  n = aliases[n] || n
  if (PRICING[n]) return n
  const prefixed = Object.keys(PRICING).filter(k => n.startsWith(k)).sort((a, b) => b.length - a.length)
  if (prefixed[0]) return prefixed[0]
  for (const [key, info] of Object.entries(PRICING)) if (n.includes(info.label.toLowerCase())) return key
  const family = n.match(/\b(haiku|sonnet|opus|fable)\b/)
  return family && family[1] ? aliases[family[1]] || null : null
}

const levels = RULES.effort_levels as readonly string[]
const rank = (e: string | null) => (e && levels.includes(e) ? levels.indexOf(e) : null)
const mult = (e: string | null) => (RULES.effort_output_multiplier as Record<string, number>)[e || 'medium'] || 1
const label = (k: string) => PRICING[k]?.label ?? k
const modelForTier = (tier: number) =>
  resolveModel((RULES.tier_names as Record<string, string>)[String(tier)]) ?? ''

const stepFor = (tier: number) =>
  (RULES.tier_commands as Record<string, string>)[String(tier)] ?? `/model ${modelForTier(tier)}`

function cost(key: string, effort: string | null) {
  const r = PRICING[key]
  if (!r) return 0
  const out = 1500 * (mult(effort) / mult('medium'))
  return (4000 * r.input + 8000 * r.cache_read + out * r.output) / 1e6
}

/** The tip for this draft on this setup, or null when none applies. */
export function tipFor(draft: string, modelKey: string | null, effort: string | null): Tip | null {
  if (!modelKey || !PRICING[modelKey] || !draft.trim()) return null
  const { taskClass, matched } = classify(draft)
  if (taskClass === 'continuation') return null
  const uc = matchUseCase(draft)
  const tier = PRICING[modelKey]?.tier ?? 0
  const cur = rank(effort)

  if (taskClass === 'complex') {
    const up = RULES.upgrade
    if (!up.enabled) return null
    const t = uc && uc.tier >= 3 ? { tier: uc.tier, effort: uc.effort } : up.target
    const modelGap = Math.max(0, t.tier - tier)
    const effortGap = cur === null ? 0 : Math.max(0, (rank(t.effort) as number) - cur)
    if (2 * modelGap + effortGap < up.min_gap) return null
    const target = modelGap ? modelForTier(t.tier) : modelKey
    const steps = [
      ...(modelGap ? [stepFor(t.tier)] : []),
      ...(effortGap ? [`/effort ${t.effort}`] : []),
    ]
    const heavy = matched.filter(m => RULES.classifier.signals.some(s => s.name === m && s.weight > 0))
    return {
      kind: 'up',
      title: uc ? `This looks like ${uc.name}.` : `This looks like complex, multi-step work${heavy.length ? ` (${heavy.slice(0, 2).join(', ')})` : ''}.`,
      body: `For this kind of task, ${label(target)}${effortGap ? ` at ${t.effort} effort` : ''} usually gets it right first time, which costs less than several retries.`,
      steps,
    }
  }

  let rec = (RULES.recommendations as Record<string, { tier: number; effort: string } | null>)[taskClass]
  if (!rec) return null
  if (uc && uc.tier < 3) rec = { tier: uc.tier, effort: uc.effort }
  const modelGap = Math.max(0, tier - rec.tier)
  const effortGap = cur === null ? 0 : Math.max(0, cur - (rank(rec.effort) as number))
  if (2 * modelGap + effortGap < 2) return null
  const target = modelGap ? modelForTier(rec.tier) : modelKey
  const targetEffort = effortGap ? rec.effort : effort
  const base = cost(target, targetEffort)
  const ratio = base ? cost(modelKey, effort) / base : 1
  const steps = [
    ...(modelGap ? [stepFor(rec.tier)] : []),
    ...(effortGap ? [`/effort ${rec.effort}`] : []),
  ]
  const what = uc ? uc.name : taskClass === 'trivial' ? 'a quick, lightweight request' : 'a routine request'
  return {
    kind: 'down',
    title: `This looks like ${what}.`,
    body:
      `${label(target)}${targetEffort ? ` at ${targetEffort} effort` : ''} usually does just as well as ` +
      `${label(modelKey)}${effort ? ` at ${effort}` : ''}` +
      (ratio >= 1.5 ? `, using about ${Math.round(ratio)}× less of your usage limit (estimate).` : '.'),
    steps,
  }
}
