import { buildSections, digestAge, formatReset, parseTime } from './workboard.js'

/** Retired item. An old board may still send it; the Work page never shows it. */
const RETIRED_IDS = new Set(['fu-queue-stopped'])

const SEVERITY_RANK = { crit: 0, warn: 1 }

/**
 * @param {unknown} value
 * @return {string}
 */
function str(value) {
	return typeof value === 'string' ? value.trim() : ''
}

/**
 * @param {unknown} value
 * @return {number|null}
 */
function num(value) {
	return typeof value === 'number' && Number.isFinite(value) ? value : null
}

/**
 * @param {object|null} board
 * @return {object|null}
 */
function unwrap(board) {
	if (!board || typeof board !== 'object' || Array.isArray(board)) {
		return null
	}
	if (Array.isArray(board.items) || board.schema != null || board.generated_at != null || board.slots != null) {
		return board
	}
	return board.data && typeof board.data === 'object' && !Array.isArray(board.data) ? board.data : board
}

/**
 * STOP files and pushdeploy flags. Read-only until WP-S4. The collector sends
 * ids and one-line reasons: `triage.flags[]` and/or `pushdeploy.flags[]`, each
 * `{id, kind?, reason|text, since?}`; kind falls back to the id prefix.
 *
 * @param {object} src board
 * @return {Array<object>}
 */
function flagRows(src) {
	const lists = []
	for (const block of [src.triage, src.pushdeploy]) {
		if (block && typeof block === 'object' && Array.isArray(block.flags)) {
			lists.push(block.flags)
		}
	}
	const rows = []
	const seen = new Set()
	for (const flag of lists.flat()) {
		if (!flag || typeof flag !== 'object') {
			continue
		}
		const id = str(flag.id) || str(flag.name)
		if (RETIRED_IDS.has(id) || seen.has(id)) {
			continue
		}
		const raw = (str(flag.kind) || id).toLowerCase()
		const kind = raw.startsWith('stop') ? 'stop' : (raw.startsWith('pushdeploy') ? 'pushdeploy' : '')
		if (!kind) {
			continue
		}
		seen.add(id)
		const reason = str(flag.reason) || str(flag.text)
		rows.push({
			key: `${kind}:${id}`,
			kind,
			severity: kind === 'stop' ? 'crit' : 'warn',
			label: kind === 'stop' ? 'STOP file' : 'Pushdeploy flag',
			cause: reason || (kind === 'stop' ? 'A STOP file is blocking work.' : 'Pushdeploy raised a flag.'),
			since: flag.since == null ? null : flag.since,
			action: 'detail',
		})
	}
	return rows
}

/**
 * @param {object|null} board
 * @param {number} nowMs
 * @return {Array<object>} crit first, then oldest first
 */
export function needsYouRows(board, nowMs) {
	const src = unwrap(board)
	if (!src) {
		return []
	}
	const rows = []
	for (const ask of buildSections(board, nowMs).needsSarge) {
		if (RETIRED_IDS.has(ask.id)) {
			continue
		}
		rows.push({
			key: `ask:${ask.id || ask.question || ask.alert}`,
			kind: ask.alert ? 'alert' : 'ask',
			severity: ask.alert ? ask.severity : 'warn',
			label: ask.alert ? 'Alert' : 'Needs Sarge',
			cause: ask.alert || ask.question,
			since: ask.sinceRaw != null ? ask.sinceRaw : null,
			sinceText: ask.askedAt || '',
			action: ask.alert ? 'detail' : 'answer',
			ask,
		})
	}
	rows.push(...flagRows(src))
	for (const row of rows) {
		row.ageS = row.since == null ? null : digestAge(row.since, nowMs)
	}
	return rows.sort((a, b) => {
		const sev = SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity]
		if (sev !== 0) {
			return sev
		}
		return (b.ageS == null ? -1 : b.ageS) - (a.ageS == null ? -1 : a.ageS)
	})
}

/**
 * @param {Array<{severity: string}>} rows
 * @return {{level: 'good'|'attention'|'blocked', count: number, label: string}}
 */
export function verdictFor(rows) {
	const crit = rows.filter((row) => row.severity === 'crit').length
	if (crit > 0) {
		return { level: 'blocked', count: crit, label: `Blocked (${crit})` }
	}
	if (rows.length > 0) {
		return { level: 'attention', count: rows.length, label: `Needs attention (${rows.length})` }
	}
	return { level: 'good', count: 0, label: 'All good' }
}

/**
 * @param {number|null} seconds
 * @return {string}
 */
export function ageText(seconds) {
	if (seconds == null) {
		return ''
	}
	if (seconds < 60) {
		return `${seconds} s`
	}
	if (seconds < 3600) {
		return `${Math.floor(seconds / 60)} min`
	}
	if (seconds < 86400) {
		return `${Math.floor(seconds / 3600)} h`
	}
	return `${Math.floor(seconds / 86400)} d`
}

/**
 * @param {number} seconds remaining, >= 0
 * @return {string}
 */
export function countdownText(seconds) {
	const s = Math.max(0, Math.floor(seconds))
	if (s === 0) {
		return 'now'
	}
	const h = Math.floor(s / 3600)
	const m = Math.floor((s % 3600) / 60)
	if (h > 0) {
		return `${h}h ${String(m).padStart(2, '0')}m`
	}
	return `${m}m ${String(s % 60).padStart(2, '0')}s`
}

/**
 * Free route strip facts. Null when freetier or summary is absent (never zeros).
 * Each fact is optional on its own; an absent count is not shown as 0.
 *
 * @param {object|null} board
 * @return {object|null}
 */
export function freeStripInfo(board) {
	const src = unwrap(board)
	const ft = src && src.freetier
	const sum = ft && typeof ft === 'object' ? ft.summary : null
	if (!sum || typeof sum !== 'object' || Array.isArray(sum)) {
		return null
	}
	const reset = sum.next_reset && typeof sum.next_reset === 'object' ? sum.next_reset : null
	const top = sum.top_ranked && typeof sum.top_ranked === 'object' ? sum.top_ranked : null
	const untilMs = reset ? parseTime(reset.until) : null
	return {
		active: num(sum.active),
		testing: num(sum.testing),
		timeout: num(sum.timeout),
		reset: reset ? {
			provider: str(reset.provider),
			untilMs,
			remainingS: num(reset.remaining_s),
			clock: untilMs == null ? null : formatReset(untilMs),
		} : null,
		top: top ? (str(top.model) || str(top.lane)) : '',
	}
}

/**
 * @param {{untilMs: number|null, remainingS: number|null}|null} reset
 * @param {number} nowMs
 * @param {number} loadedMs when the board was read, for the remaining_s fallback
 * @return {number|null} seconds left
 */
export function resetRemaining(reset, nowMs, loadedMs) {
	if (!reset) {
		return null
	}
	if (reset.untilMs != null) {
		return Math.max(0, Math.ceil((reset.untilMs - nowMs) / 1000))
	}
	if (reset.remainingS != null) {
		return Math.max(0, reset.remainingS - Math.floor((nowMs - loadedMs) / 1000))
	}
	return null
}
