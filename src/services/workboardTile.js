/**
 * Home work-board tile view-model.
 *
 * Home shows one work-board tile: the problem count grouped by reason, and a
 * provider-health dot. This module turns the schema-1 board — the same body
 * GET /apps/nc_tower/tower/workboard returns to the Work tab — into that shape,
 * so the tile interpolates plain strings and the grouping can be checked
 * without a mount. No second schema: the problem rows are the Work tab's own
 * buildSections output, and every field read here is on the sidecar allowlist in
 * sidecar/workboard.py.
 */

import { buildSections } from './workboard.js'

/** Ok ratio at or above this reads green. */
const OK_RATIO_GREEN = 0.6
/** Ok ratio at or above this reads amber. */
const OK_RATIO_AMBER = 0.3

/** Payload dot level -> SeverityDot level. */
export const DOT_LEVEL = Object.freeze({
	green: 'ok',
	amber: 'warn',
	red: 'crit',
	unknown: 'idle',
})

/**
 * The board object, unwrapping the sidecar {ok, data} envelope the same way
 * buildSections does. Anything that is not an object reads as an empty board.
 *
 * @param {object|null|undefined} board raw body
 * @return {object}
 */
function boardBody(board) {
	if (!board || typeof board !== 'object' || Array.isArray(board)) {
		return {}
	}
	const inner = board.data && typeof board.data === 'object' && !Array.isArray(board.data)
		? board.data
		: board
	return inner && typeof inner === 'object' && !Array.isArray(inner) ? inner : {}
}

/**
 * @param {*} value
 * @return {string}
 */
function str(value) {
	return typeof value === 'string' ? value.trim() : ''
}

/**
 * @param {*} value
 * @return {number}
 */
function num(value) {
	const n = Number(value)
	return Number.isFinite(n) ? n : 0
}

/**
 * @param {string} value
 * @return {string}
 */
function titleCase(value) {
	const words = value.split(/[-_\s]+/).filter(Boolean)
	return words
		.map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
		.join(' ')
}

/**
 * Problem count grouped by reason, biggest group first.
 *
 * Every repeated warning collapses into one line carrying its count, so the
 * tile answers "how many problems, of what kind" instead of reprinting the
 * Problems section row for row. A row the board did not label falls back to its
 * stage.
 *
 * @param {object|null|undefined} board raw body
 * @return {{total: number, reasons: Array<{reason: string, count: number}>}}
 */
export function problemSummary(board) {
	const rows = buildSections(board, Date.now()).problems
	const items = boardBody(board).items
	const byId = new Map()
	if (Array.isArray(items)) {
		for (const item of items) {
			const id = str(item && item.id)
			if (id) {
				byId.set(id, item)
			}
		}
	}
	const counts = new Map()
	for (const row of rows) {
		const item = byId.get(row.id) || null
		const reason = str(item && item.reason)
			|| str(item && item.problem)
			|| titleCase(str(row.stageLabel) || 'unknown')
		counts.set(reason, (counts.get(reason) || 0) + 1)
	}
	const reasons = [...counts].map(([reason, count]) => ({ reason, count }))
	reasons.sort((a, b) => b.count - a.count || a.reason.localeCompare(b.reason))
	return { total: rows.length, reasons }
}

/**
 * One provider-health dot per provider the payload carries.
 *
 * green at 60%+ ok, amber at 30%+ or while the provider is backing off, red
 * below that. A provider with no runs has no evidence either way and reads
 * neutral rather than healthy.
 *
 * @param {object|null|undefined} board raw body
 * @return {Array<{provider: string, level: string, dotLevel: string, label: string}>}
 */
export function providerDots(board) {
	const providers = boardBody(board).providers
	if (!Array.isArray(providers)) {
		return []
	}
	const rows = []
	for (const entry of providers) {
		const provider = str(entry && entry.id)
		if (!provider) {
			continue
		}
		const runs = num(entry.runs)
		const ok = num(entry.ok)
		const backingOff = num(entry.backoff_s) > 0
		const ratio = runs > 0 ? ok / runs : null
		// Backoff wins, including over a red ratio: the provider is paused
		// right now, which is the same rule provider_health.py applies.
		let level = 'unknown'
		if (backingOff) {
			level = 'amber'
		} else if (ratio == null) {
			level = 'unknown'
		} else if (ratio >= OK_RATIO_GREEN) {
			level = 'green'
		} else if (ratio >= OK_RATIO_AMBER) {
			level = 'amber'
		} else {
			level = 'red'
		}
		rows.push({
			provider,
			level,
			dotLevel: DOT_LEVEL[level],
			label: providerLabel(provider, runs, ok, entry, backingOff),
		})
	}
	return rows.sort((a, b) => a.provider.localeCompare(b.provider))
}

/**
 * @param {string} provider provider id
 * @param {number} runs runs in the window
 * @param {number} ok successful runs
 * @param {object} entry provider row
 * @param {boolean} backingOff provider is in a backoff right now
 * @return {string}
 */
function providerLabel(provider, runs, ok, entry, backingOff) {
	const parts = [`${provider} ${runs > 0 ? `${ok}/${runs} ok` : 'no runs yet'}`]
	const rate = num(entry.rate_limits)
	const timeouts = num(entry.timeouts)
	if (rate) {
		parts.push(`${rate} rate limit${rate === 1 ? '' : 's'}`)
	}
	if (timeouts) {
		parts.push(`${timeouts} timeout${timeouts === 1 ? '' : 's'}`)
	}
	if (backingOff) {
		parts.push('backing off')
	}
	return parts.join(', ')
}