/**
 * Next up and Queue tab.
 *
 * Reads the optional freetier.queue block (WP-D1: counts plus next[]) and
 * the optional pipeline block (WP-D2: items, counts, in_flight). Either
 * block may be absent. This module never reads the retired FU queues[]
 * list (Sarge r2 ruling, work-page-redesign.md F7) and never builds HTML.
 */

const RETIRED_FU = new Set(['fu', 'queue', 'fu-queue', 'fu_queue'])
const HELD_STATES = new Set(['held', 'hold_ready'])
const WAITING_STATES = new Set([
	'queued',
	'held',
	'pending',
	'blocked',
	'blocked_input',
	'hold_ready',
	'needs_alfred',
	'needs_rebase',
	'paid_wait',
	'waiting',
	'usage_stop',
])
const NEXT_LIMIT = 5

/**
 * @param {string} value
 * @return {boolean}
 */
export function isRetiredFuId(value) {
	if (typeof value !== 'string') {
		return false
	}
	const id = value.trim().toLowerCase()
	return RETIRED_FU.has(id) || id.startsWith('fu-queue')
}

/**
 * @param {Array<string>|undefined} chips
 * @return {Array<string>}
 */
export function withoutRetiredFuChips(chips) {
	if (!Array.isArray(chips)) {
		return []
	}
	return chips.filter((chip) => typeof chip === 'string' && !/^FU queue\b/i.test(chip))
}

/**
 * @param {string} search
 * @return {'board'|'queue'}
 */
export function initialWorkTab(search) {
	const params = new URLSearchParams(typeof search === 'string' ? search : '')
	return params.get('tab') === 'queue' ? 'queue' : 'board'
}

/**
 * @param {*} value
 * @return {string}
 */
function text(value) {
	return typeof value === 'string' ? value.trim() : ''
}

/**
 * @param {*} value
 * @return {number|null}
 */
function positiveInt(value) {
	if (typeof value === 'boolean' || !Number.isFinite(value)) {
		return null
	}
	const number = Math.trunc(value)
	return number > 0 ? number : null
}

/**
 * @param {object|null|undefined} row
 * @return {boolean}
 */
function rowIsRetiredFu(row) {
	if (!row || typeof row !== 'object') {
		return false
	}
	return isRetiredFuId(row.id) || isRetiredFuId(row.name) || isRetiredFuId(row.queue) || isRetiredFuId(row.source)
}

/**
 * @param {object} row
 * @return {string}
 */
function rowState(row) {
	return (text(row.state) || text(row.status)).toLowerCase()
}

/**
 * Plain-text reason a waiting job has not started.
 *
 * @param {object} row
 * @param {number} position
 * @return {string}
 */
export function whyWaiting(row, position) {
	const state = rowState(row)
	const reason = text(row.reason)
	const heldReason = text(row.hold_reason)
	const usage = row.usage_stop === true || state === 'usage_stop' || /usage stop/i.test(reason)
	if (usage) {
		const windowLabel = text(row.window)
		const resets = text(row.resets_at) || text(row.resets)
		if (windowLabel) {
			const sentence = `waiting for ${windowLabel}`
			return resets ? `usage stop — ${sentence}, resets ${resets}` : `usage stop — ${sentence}`
		}
		if (/waiting for /i.test(reason)) {
			return `usage stop — ${reason}`
		}
		if (reason && !/usage stop/i.test(reason)) {
			return `usage stop — ${reason}`
		}
		return 'usage stop'
	}
	if (HELD_STATES.has(state) || heldReason) {
		return `held — ${heldReason || reason || 'reason not reported'}`
	}
	const place = positiveInt(position)
	if (place != null) {
		return reason ? `queue position ${place} — ${reason}` : `queue position ${place}`
	}
	return reason
}

/**
 * @param {object|null|undefined} board
 * @return {object|null}
 */
function ftqQueue(board) {
	const freetier = board && board.freetier
	if (!freetier || typeof freetier !== 'object' || Array.isArray(freetier)) {
		return null
	}
	const queue = freetier.queue
	if (!queue || typeof queue !== 'object' || Array.isArray(queue)) {
		return null
	}
	return queue
}

/**
 * @param {object|null|undefined} board
 * @return {object|null}
 */
function pipelineOf(board) {
	const pipeline = board && board.pipeline
	if (!pipeline || typeof pipeline !== 'object' || Array.isArray(pipeline)) {
		return null
	}
	return pipeline
}

/**
 * @param {object} pipeline
 * @return {Array<object>}
 */
function pipelineList(pipeline) {
	if (Array.isArray(pipeline.items)) {
		return pipeline.items
	}
	if (Array.isArray(pipeline.queue)) {
		return pipeline.queue
	}
	return []
}

/**
 * @param {Array<object>} list
 * @param {string} source
 * @return {Array<object>}
 */
function collectRows(list, source) {
	const rows = []
	list.forEach((row, index) => {
		if (!row || typeof row !== 'object' || rowIsRetiredFu(row)) {
			return
		}
		const state = rowState(row)
		if (source === 'jobadvance' && !WAITING_STATES.has(state)) {
			return
		}
		const id = text(row.id) || text(row.name) || `${source}-${index + 1}`
		rows.push({
			raw: row,
			id,
			title: text(row.title) || text(row.name) || id,
			source,
			explicit: positiveInt(row.position),
		})
	})
	return rows
}

/**
 * @param {Array<object>} rows
 * @return {Array<object>}
 */
function rankRows(rows) {
	const explicit = rows.filter((row) => row.explicit != null).sort((a, b) => a.explicit - b.explicit)
	const plain = rows.filter((row) => row.explicit == null)
	let next = explicit.reduce((max, row) => Math.max(max, row.explicit), 0) + 1
	return explicit.concat(plain).map((row) => {
		const position = row.explicit != null ? row.explicit : next++
		return {
			id: row.id,
			title: row.title,
			source: row.source,
			position,
			why: whyWaiting(row.raw, position),
		}
	})
}

/**
 * @param {object|null|undefined} board
 * @return {Array<object>}
 */
function mergedWaiting(board) {
	const ftq = ftqQueue(board)
	const pipeline = pipelineOf(board)
	const ftqNext = ftq && Array.isArray(ftq.next) ? ftq.next : []
	const jobadvance = pipeline ? pipelineList(pipeline) : []
	const seen = new Set()
	const rows = []
	for (const row of collectRows(ftqNext, 'ftq').concat(collectRows(jobadvance, 'jobadvance'))) {
		const key = `${row.source}:${row.id}`
		if (seen.has(key)) {
			continue
		}
		seen.add(key)
		rows.push(row)
	}
	return rankRows(rows)
}

/**
 * @param {object|null|undefined} board
 * @return {{reported: boolean, rows: Array<object>, more: number}}
 */
export function nextUp(board) {
	const reported = ftqQueue(board) != null || pipelineOf(board) != null
	if (!reported) {
		return { reported: false, rows: [], more: 0 }
	}
	const ranked = mergedWaiting(board)
	return {
		reported: true,
		rows: ranked.slice(0, NEXT_LIMIT),
		more: Math.max(0, ranked.length - NEXT_LIMIT),
	}
}

/**
 * @param {object|null|undefined} counts
 * @return {Array<{state: string, count: number}>}
 */
function countRows(counts) {
	if (!counts || typeof counts !== 'object' || Array.isArray(counts)) {
		return []
	}
	const rows = []
	for (const state of Object.keys(counts)) {
		const name = text(state)
		const count = counts[state]
		if (!name || typeof count === 'boolean' || !Number.isFinite(count) || count < 0) {
			continue
		}
		rows.push({ state: name, count: Math.trunc(count) })
	}
	rows.sort((a, b) => a.state.localeCompare(b.state))
	return rows
}

/**
 * @param {object} row
 * @return {{id: string, line: string}|null}
 */
function chainLine(row) {
	if (!row || typeof row !== 'object' || rowIsRetiredFu(row)) {
		return null
	}
	const id = text(row.id) || text(row.name) || 'chain'
	const parts = [text(row.kind), text(row.builder), text(row.model)].filter(Boolean)
	const next = text(row.next)
	const status = text(row.status)
	if (next) {
		parts.push(`next ${next}`)
	}
	if (status) {
		parts.push(status)
	}
	return { id, line: parts.join(' · ') || id }
}

/**
 * @param {object|null|undefined} board
 * @return {object}
 */
export function queueTab(board) {
	const ftq = ftqQueue(board)
	const pipeline = pipelineOf(board)
	const ranked = (ftq || pipeline) ? mergedWaiting(board) : []
	const held = []
	const seenHeld = new Set()
	const pushHeld = (row) => {
		if (!row || seenHeld.has(row.id) || !row.why.startsWith('held')) {
			return
		}
		seenHeld.add(row.id)
		held.push({ id: row.id, title: row.title, why: row.why })
	}
	for (const row of ranked) {
		pushHeld(row)
	}
	if (pipeline && Array.isArray(pipeline.held)) {
		pipeline.held.forEach((row, index) => {
			if (!row || typeof row !== 'object' || rowIsRetiredFu(row)) {
				return
			}
			const id = text(row.id) || text(row.name) || `held-${index + 1}`
			let why = whyWaiting(row, positiveInt(row.position) || 0)
			if (!why.startsWith('held')) {
				const reason = text(row.reason) || text(row.hold_reason) || 'reason not reported'
				why = `held — ${reason}`
			}
			pushHeld({
				id,
				title: text(row.title) || text(row.name) || id,
				why,
			})
		})
	}
	const chains = []
	const chainSource = pipeline
		? (Array.isArray(pipeline.in_flight) ? pipeline.in_flight : (Array.isArray(pipeline.chains) ? pipeline.chains : []))
		: []
	for (const row of chainSource) {
		const line = chainLine(row)
		if (line) {
			chains.push(line)
		}
	}
	return {
		reported: ftq != null || pipeline != null,
		ftqReported: ftq != null,
		pipelineReported: pipeline != null,
		counts: ftq ? countRows(ftq.counts) : [],
		jobs: ranked.filter((row) => row.source === 'jobadvance'),
		chains,
		held,
	}
}
