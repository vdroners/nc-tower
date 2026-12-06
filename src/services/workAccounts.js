/**
 * Work page Accounts tiles view-model (WP-U3-TILES).
 *
 * Reads `board.accounts[]` (collector WP-D3, sidecar ACCOUNT_SPEC). Every
 * block is optional: a missing figure is "not reported", never 0. Profile 1
 * is "Overage: never" whatever the board says. This module has no overage
 * action; it only renders state. Times go through formatReset (PT).
 */

import { formatReset } from './workboard.js'

const NOT_REPORTED = 'not reported'
export const ACCOUNT_ORDER = Object.freeze(['p1', 'p2', 'codex', 'cursor', 'supergrok', 'free'])

/** Account state names (sidecar ACCOUNT_STATES) -> SeverityDot levels. */
const STATE_LEVEL = Object.freeze({
	ok: 'ok', green: 'ok', warn: 'warn', amber: 'warn', crit: 'crit', red: 'crit',
	idle: 'idle', unknown: 'idle', stale: 'idle',
})
const STATE_TEXT = Object.freeze({ ok: 'OK', warn: 'Needs attention', crit: 'Failing', idle: 'No data' })

const obj = (v) => (v && typeof v === 'object' && !Array.isArray(v) ? v : null)
const str = (v) => (typeof v === 'string' && v.trim() !== '' ? v.trim() : null)
function num(v) {
	if (typeof v === 'number' && Number.isFinite(v)) {
		return v
	}
	return typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v)) ? Number(v) : null
}
const pctText = (v) => (num(v) == null ? NOT_REPORTED : `${Math.round(num(v) * 10) / 10}%`)

function concurrencyText(used, max) {
	if (used == null) {
		return NOT_REPORTED
	}
	return max == null ? `${used} running` : `${used}/${max}`
}

function windowRow(raw, boardStale) {
	const w = obj(raw)
	if (!w) {
		return null
	}
	const pct = num(w.pct)
	return {
		label: str(w.label) || 'Window',
		percent: pct != null && pct >= 0 ? pct : null,
		pctText: pctText(pct),
		resetText: formatReset(w.resets_at),
		stale: boardStale || w.stale === true,
	}
}

const oldMark = (t, old) => (t && old ? `${t} (old)` : t)

function countdown(seconds) {
	const s = num(seconds)
	if (s == null || s <= 0) {
		return null
	}
	const m = Math.ceil(s / 60)
	return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min left` : `${m} min left`
}

function usd(v) {
	const n = num(v)
	return n == null ? NOT_REPORTED : `$${n.toFixed(2)}`
}

function countText(v) {
	const n = num(v)
	return n == null ? NOT_REPORTED : String(Math.round(n))
}

/** Real figures only; the labelled estimate is a separate line, label fixed. */
function figures(a, free) {
	const u = obj(a.usage) || {}
	const c = obj(a.cost) || {}
	const est = num(c.estimate_usd)
	return {
		percentText: pctText(u.pct),
		jobsText: countText(u.jobs != null ? u.jobs : (obj(a.jobs) || {}).today),
		tokensText: countText(u.tokens),
		todayText: usd(c.today_usd),
		weekText: usd(c.week_usd),
		overageUsdText: free ? null : usd(c.overage_usd != null ? c.overage_usd : u.overage_usd),
		estimateText: free || est == null ? null : `$${est.toFixed(2)}`,
	}
}

function overageRow(id, raw, free, boardStale) {
	if (id === 'p1') {
		return { state: 'never', text: 'Overage: never', untilText: null, countdownText: null }
	}
	if (free) {
		return null
	}
	const o = obj(raw) || {}
	const state = ['never', 'off', 'on', 'expiring'].includes(o.state) ? o.state : null
	const text = { never: 'Overage: never', off: 'Overage: off', on: 'Overage: on', expiring: 'Overage: ending soon' }[state]
		|| `Overage: ${NOT_REPORTED}`
	const live = state === 'on' || state === 'expiring'
	return {
		state,
		text,
		untilText: live ? oldMark(formatReset(o.until), boardStale) : null,
		countdownText: live ? oldMark(countdown(o.remaining_s), boardStale) : null,
	}
}

function tile(raw, boardStale) {
	const a = obj(raw)
	const id = a && str(a.id)
	if (!id || !ACCOUNT_ORDER.includes(id)) {
		return null
	}
	const conc = obj(a.concurrency)
	const state = boardStale ? 'stale' : (str(a.state) || 'unknown')
	const level = STATE_LEVEL[state] || 'idle'
	return {
		id,
		label: str(a.label) || id,
		plan: str(a.plan),
		state,
		level,
		stateText: STATE_TEXT[level],
		concurrencyText: concurrencyText(conc ? num(conc.used) : null, conc ? num(conc.max) : null),
		windows: (Array.isArray(a.windows) ? a.windows : []).map((w) => windowRow(w, boardStale)).filter(Boolean),
		overage: overageRow(id, a.overage, id === 'free', boardStale),
		figures: figures(a, id === 'free'),
	}
}

/**
 * @param {object|null|undefined} board
 * @param {boolean} [stale]
 * @return {{tiles: Array<object>, any: boolean}}
 */
export function accountTiles(board, stale = false) {
	const list = board && Array.isArray(board.accounts) ? board.accounts : []
	const seen = new Set()
	const tiles = list.map((a) => tile(a, stale)).filter((t) => {
		if (!t || seen.has(t.id)) {
			return false
		}
		seen.add(t.id)
		return true
	})
	tiles.sort((x, y) => ACCOUNT_ORDER.indexOf(x.id) - ACCOUNT_ORDER.indexOf(y.id))
	return { tiles, any: tiles.length > 0 }
}

export default { accountTiles }
