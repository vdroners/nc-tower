/**
 * Work tab usage panel view-model.
 *
 * Reads the usage data the schema-1 board already carries: the per-provider
 * health strip (the sidecar allowlist fields), the usage ledger
 * (today/week/saved dollars), and any per-slice cost roll-up the collector
 * attaches to items (`to_merge_usd`, `usd_per_verified_item`, `cost_usd`).
 *
 * A figure stays null until its field is really on the board, so the panel
 * can draw an honest "—" instead of a fabricated number. Provider state
 * mirrors tools/workboard/provider_health.py: ok/runs decides green, amber
 * or red, and a back-off in flight is amber. This module never builds HTML.
 */

import { formatReset } from './workboard.js'

const PROVIDER_LABEL = Object.freeze({
	'claude-p1': 'Claude p1',
	'claude-p2': 'Claude p2',
	grok: 'SuperGrok',
	codex: 'Codex',
	cursor: 'Cursor',
})

/** provider_health.py state names -> the levels SeverityDot accepts. */
const PROVIDER_LEVEL = Object.freeze({
	green: 'ok',
	amber: 'warn',
	red: 'crit',
	unknown: 'idle',
	stale: 'idle',
})

const UNKNOWN = '—'

/**
 * @param {object|null|undefined} board raw body, or the {ok, data} wrapper
 * @return {object|null}
 */
function asBoard(board) {
	if (!board || typeof board !== 'object' || Array.isArray(board)) {
		return null
	}
	const direct = Array.isArray(board.items)
		|| board.schema != null
		|| board.generated_at != null
		|| board.slots != null
		|| Array.isArray(board.providers)
		|| board.ledger != null
		|| board.rollup != null
		|| board.cost_rollup != null
	if (direct) {
		return board
	}
	if (board.data && typeof board.data === 'object' && !Array.isArray(board.data)) {
		return board.data
	}
	return board
}

/**
 * @param {unknown} value
 * @return {number|null} a finite integer, or null when the field is absent
 */
function intOrNull(value) {
	if (typeof value === 'number' && Number.isFinite(value)) {
		return Math.trunc(value)
	}
	if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) {
		return Math.trunc(Number(value))
	}
	return null
}

/**
 * @param {unknown} value
 * @return {number|null} a finite number, or null when the field is absent
 */
function moneyOrNull(value) {
	if (typeof value === 'number' && Number.isFinite(value)) {
		return value
	}
	if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) {
		return Number(value)
	}
	return null
}

/**
 * @param {unknown} value
 * @return {string|null} a trimmed non-empty string, or null
 */
function lineOrNull(value) {
	return typeof value === 'string' && value.trim() !== '' ? value.trim() : null
}

/**
 * @param {unknown} value dollars
 * @return {string} "$1.23", or the em dash when the board has no number
 */
export function money(value) {
	const n = moneyOrNull(value)
	return n == null ? UNKNOWN : `$${n.toFixed(2)}`
}

/**
 * @param {number|null} count
 * @return {string} "3 rate limits", omitting the noun when the count is 0
 */
function detailLabel(count, singular, plural) {
	if (count == null || count <= 0) {
		return null
	}
	return `${count} ${count === 1 ? singular : plural}`
}

/**
 * One provider health row. State follows the collector's own rule so the
 * strip never disagrees with it.
 *
 * @param {object} raw provider entry from the board
 * @return {object|null} null when the row has no provider id
 */
function providerRow(raw, stale) {
	const source = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
	const id = lineOrNull(source.id)
	if (!id) {
		return null
	}
	const runs = intOrNull(source.runs)
	const ok = intOrNull(source.ok)
	const rateLimits = intOrNull(source.rate_limits)
	const timeouts = intOrNull(source.timeouts)
	const emptyReplies = intOrNull(source.empty_replies)
	const backoffS = intOrNull(source.backoff_s)
	// provider_health.py writes backoff_now. The sidecar allowlist keeps
	// backoff_s. Either field, when present, means a back-off is in flight.
	const blockedReason = lineOrNull(source.blocked_reason)
	const backoffNow = source.backoff_now === true || Boolean(blockedReason) || (backoffS != null && backoffS > 0)
	let state = 'unknown'
	if (runs != null && ok != null && runs > 0) {
		const ratio = ok / runs
		state = ratio >= 0.6 ? 'green' : (ratio >= 0.3 ? 'amber' : 'red')
	}
	if (Object.prototype.hasOwnProperty.call(PROVIDER_LEVEL, source.state)) {
		state = source.state
	}
	if (stale || state === 'stale') {
		state = 'stale'
	} else if (backoffNow) {
		state = 'amber'
	}
	const lastSuccess = lineOrNull(source.last_success)
	return {
		id,
		label: PROVIDER_LABEL[id] || id,
		blockedReason,
		resetText: formatReset(source.reset_at),
		runs,
		ok,
		rateLimits,
		timeouts,
		emptyReplies,
		backoffS,
		backoffNow,
		state,
		level: PROVIDER_LEVEL[state],
		runsText: runs == null ? UNKNOWN : `${ok == null ? '?' : ok}/${runs} ok`,
		rateLimitsText: detailLabel(rateLimits, 'rate limit', 'rate limits'),
		timeoutsText: detailLabel(timeouts, 'timeout', 'timeouts'),
		emptyRepliesText: detailLabel(emptyReplies, 'empty reply', 'empty replies'),
		lastSuccessText: lastSuccess == null ? 'last success —' : `last success ${lastSuccess}`,
		backoffText: backoffNow ? 'back-off now' : null,
	}
}

/**
 * Provider health strip, board order.
 *
 * @param {object|null|undefined} board
 * @return {Array<object>}
 */
export function providerRows(board, stale = false) {
	const src = asBoard(board)
	if (!src || !Array.isArray(src.providers)) {
		return []
	}
	const rows = []
	for (const raw of src.providers) {
		const row = providerRow(raw, stale)
		if (row) {
			rows.push(row)
		}
	}
	return rows
}

function profileRows(claude, boardStale) {
	if (!claude || !claude.profiles) {
		return []
	}
	return ['p1', 'p2'].map((id) => {
		const profile = claude.profiles[id] || {}
		const resets = profile.resets || {}
		const windows = [
			{ label: '5 h', value: profile.five_hour, reset: formatReset(resets.five_hour) },
			{ label: 'Weekly', value: profile.seven_day, reset: formatReset(resets.seven_day) },
		].map(({ label, value, reset }) => ({
			label, reset, percent: Number.isFinite(value) && value >= 0 && value <= 1 ? value * 100 : null,
		}))
		const hasReading = windows.some((window) => window.percent != null) || Boolean(profile.read_at)
		return {
			id,
			windows,
			state: !hasReading ? 'Unknown' : (boardStale || profile.stale === true ? 'Stale' : ''),
			holdUntil: profile.on_hold === true ? formatReset(profile.hold_until) : null,
			age: Number.isFinite(profile.age_s) && profile.age_s >= 0 ? Math.floor(profile.age_s / 60) : null,
		}
	})
}

function poolRows(pools, boardStale) {
	if (!Array.isArray(pools)) {
		return []
	}
	return pools.flatMap((pool) => {
		switch (pool && pool.id) {
		case 'cursor-pool': {
			const value = Number.isFinite(pool.pct) ? `${pool.pct}%` : UNKNOWN
			const reset = formatReset(pool.resets)
			const state = boardStale || pool.stale === true ? 'Stale' : null
			return [{ id: pool.id, text: [`Cursor ${value}`, reset && `resets ${reset}`, state].filter(Boolean).join(' · ') }]
		}
		case 'composer-trial':
			return [{ id: pool.id, text: `Composer trial ${intOrNull(pool.count) ?? UNKNOWN}/${intOrNull(pool.limit) ?? UNKNOWN}` }]
		case 'grok-paid-wait': {
			const since = formatReset(pool.since)
			const text = ['SuperGrok blocked', pool.reason, since && `since ${since}`].filter(Boolean).join(' · ')
			return [{ id: pool.id, text }]
		}
		default:
			return []
		}
	})
}

/**
 * Usage ledger. savedUsd reads "partial" while token totals are incomplete,
 * so the panel never claims a dollar figure it cannot sum (plan item 8).
 *
 * @param {object|null|undefined} board
 * @return {object}
 */
export function ledgerInfo(board) {
	const src = asBoard(board)
	const raw = src && typeof src.ledger === 'object' && !Array.isArray(src.ledger) ? src.ledger : null
	const today = raw ? moneyOrNull(raw.today_usd) : null
	const week = raw ? moneyOrNull(raw.week_usd) : null
	const saved = raw ? moneyOrNull(raw.saved_usd) : null
	const partial = raw ? raw.partial === true : false
	const basis = raw ? lineOrNull(raw.saved_basis) : null
	return {
		today,
		week,
		saved,
		partial,
		basis,
		todayText: money(today),
		weekText: money(week),
		savedText: partial ? 'partial' : money(saved),
		basisText: basis == null ? UNKNOWN : basis,
	}
}

/**
 * @param {number|null} count
 * @param {string} singular
 * @param {string} plural
 * @return {string|null} "0 builds" when the count is present, null when it is not
 */
function countPhrase(count, singular, plural) {
	if (count == null) {
		return null
	}
	return `${count} ${count === 1 ? singular : plural}`
}

/**
 * Builds, gates, and reruns that make up "$ to merge". A missing count is
 * left out. A present zero stays, so the panel does not invent a blank.
 *
 * @param {object} source
 * @return {string|null}
 */
function effortText(source) {
	const parts = [
		countPhrase(intOrNull(source.builds), 'build', 'builds'),
		countPhrase(intOrNull(source.gates), 'gate', 'gates'),
		countPhrase(intOrNull(source.reruns), 'rerun', 'reruns'),
		countPhrase(intOrNull(source.merge_tests), 'merge test', 'merge tests'),
	].filter(Boolean)
	return parts.length ? parts.join(' · ') : null
}

/**
 * One per-slice cost row. A slice that has not merged shows no "$ to merge"
 * figure; a slice with no cost fields and no roll-up counts is dropped.
 *
 * @param {object} raw item or roll-up entry
 * @param {string} id
 * @param {string} title
 * @return {object|null}
 */
function sliceRow(raw, id, title) {
	const source = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
	const toMerge = moneyOrNull(source.to_merge_usd)
	const perPassed = moneyOrNull(source.usd_per_verified_item)
	const cost = moneyOrNull(source.cost_usd)
	const effort = effortText(source)
	if (toMerge == null && perPassed == null && cost == null && effort == null) {
		return null
	}
	return {
		id,
		title,
		toMerge,
		perPassed,
		cost,
		effortText: effort,
		kind: lineOrNull(source.cost_kind),
		toMergeText: money(toMerge),
		perPassedText: money(perPassed),
		costText: money(cost),
	}
}

/**
 * Per-slice roll-up rows. Item-level cost fields first, then a board-level
 * roll-up map keyed by item id; one row per item either way.
 *
 * @param {object|null|undefined} board
 * @return {Array<object>}
 */
export function sliceRows(board) {
	const src = asBoard(board)
	if (!src) {
		return []
	}
	const rows = []
	const seen = new Set()
	const items = Array.isArray(src.items) ? src.items : []
	const titles = new Map()
	for (const item of items) {
		const id = item && typeof item === 'object' ? lineOrNull(item.id) : null
		const title = id && lineOrNull(item.title)
		if (id && title && !titles.has(id)) {
			titles.set(id, title)
		}
	}
	for (const item of items) {
		if (!item || typeof item !== 'object') {
			continue
		}
		const id = lineOrNull(item.id)
		if (!id || seen.has(id)) {
			continue
		}
		const row = sliceRow(item, id, lineOrNull(item.title) || id)
		if (row) {
			seen.add(id)
			rows.push(row)
		}
	}
	const rollup = src.rollup != null ? src.rollup : src.cost_rollup
	if (rollup && typeof rollup === 'object' && !Array.isArray(rollup)) {
		for (const id of Object.keys(rollup)) {
			if (seen.has(id)) {
				continue
			}
			const row = sliceRow(rollup[id], id, titles.get(id) || id)
			if (row) {
				seen.add(id)
				rows.push(row)
			}
		}
	}
	return rows
}

/**
 * Everything the Work tab usage panel renders.
 *
 * @param {object|null|undefined} board
 * @return {object} panel state; `any` is false when the board carries no usage data
 */
export function usagePanel(board, stale = false) {
	const src = asBoard(board)
	const profiles = profileRows(src && src.claude, stale)
	const pools = poolRows(src && src.pools, stale)
	const providers = providerRows(src, stale)
	const ledger = ledgerInfo(board)
	const slices = sliceRows(board)
	const known = slices.map((row) => row.toMerge).filter((value) => value != null)
	const toMergeTotal = known.length ? known.reduce((sum, value) => sum + value, 0) : null
	const hasLedger = ledger.today != null || ledger.week != null
		|| ledger.saved != null || ledger.basis != null || ledger.partial
		|| Boolean(src && src.ledger && ['today_usd', 'week_usd'].some((key) => Object.prototype.hasOwnProperty.call(src.ledger, key)))
	return {
		profiles,
		pools,
		providers,
		ledger,
		slices,
		toMergeTotal,
		toMergeTotalText: money(toMergeTotal),
		hasProviders: providers.length > 0,
		hasLedger,
		hasSlices: slices.length > 0,
		any: profiles.length > 0 || pools.length > 0 || providers.length > 0 || hasLedger || slices.length > 0,
	}
}

export default { money, providerRows, ledgerInfo, sliceRows, usagePanel }