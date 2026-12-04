/**
 * Home work-board tile view-model.
 *
 * Home shows one work-board tile: the problem count grouped by reason, and a
 * provider-health dot. This module turns the schema-1 board — the same body
 * GET /apps/nc_tower/tower/workboard returns to the Work tab — into that shape,
 * so the tile interpolates plain strings and the grouping can be checked
 * without a mount. The tile counts the same open Needs Sarge entries the Work tab displays.
 * Every field read here is on the sidecar allowlist in
 * sidecar/workboard.py.
 */

import { buildSections, headerInfo, needsSargeRows } from './workboard.js'
import { providerRows } from './workUsage.js'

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
 * Needs Sarge list row for row. Older boards fall back to item problem rows.
 *
 * @param {object|null|undefined} board raw body
 * @return {{total: number, reasons: Array<{reason: string, count: number}>}}
 */
export function problemSummary(board) {
	const source = boardBody(board)
	const counts = new Map()
	let labels
	if (Array.isArray(source.needs_sarge)) {
		labels = needsSargeRows(source.needs_sarge).map((row) => row.alert || row.question || 'Needs Sarge')
	} else {
		// Older boards only have item problems.
		labels = buildSections(board, Date.now()).problems.map((row) => (
			str(row.reason) || titleCase(str(row.stageLabel) || 'unknown')
		))
	}
	for (const reason of labels) {
		counts.set(reason, (counts.get(reason) || 0) + 1)
	}
	const reasons = [...counts].map(([reason, count]) => ({ reason, count }))
	reasons.sort((a, b) => b.count - a.count || a.reason.localeCompare(b.reason))
	return { total: labels.length, reasons }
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
	const stale = headerInfo(board, Date.now()).stale
	return providerRows(board, stale).map((row) => {
		const counts = row.runs === 0
			? 'no runs yet'
			: (row.runs == null ? 'runs unknown' : row.runsText)
		const parts = [
			`${row.id} ${counts}`,
			row.rateLimitsText,
			row.timeoutsText,
			row.state === 'stale' && 'stale',
			row.blockedReason || (row.backoffNow && 'backing off'),
			row.resetText && `resets ${row.resetText}`,
		]
		return {
			provider: row.id,
			level: row.state === 'stale' ? 'unknown' : row.state,
			dotLevel: row.level,
			label: parts.filter(Boolean).join(', '),
		}
	}).sort((a, b) => a.provider.localeCompare(b.provider))
}
