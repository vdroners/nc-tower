/**
 * Dispatch board view-model (TFS-16).
 *
 * Turns the optional board.dispatch block (TFS-13 collector, TFS-15
 * allowlist) into seven pipeline columns of slice cards. Read-only:
 * this module copies text the snapshot already carries and never
 * builds HTML, grants, or decides a land. A missing block, or a null
 * slices list, is "no reading" — never a made-up zero.
 */

export const DISPATCH_COLUMNS = Object.freeze([
	{ id: 'queued', label: 'Queued' },
	{ id: 'building', label: 'Building' },
	{ id: 'review', label: 'Review' },
	{ id: 'fix', label: 'Fix' },
	{ id: 'merging', label: 'Merging' },
	{ id: 'landed', label: 'Landed' },
	{ id: 'held', label: 'Held' },
])

import { buildProblems } from './dispatchProblems.js'

/** A snapshot older than this is labelled stale. */
export const STALE_AFTER_MS = 10 * 60 * 1000

const COLUMN_LABEL = {}
for (const column of DISPATCH_COLUMNS) {
	COLUMN_LABEL[column.id] = column.label
}

/**
 * @param {*} value
 * @return {boolean}
 */
function plainObject(value) {
	return value != null && typeof value === 'object' && !Array.isArray(value)
}

/**
 * @param {*} value
 * @return {string}
 */
function text(value) {
	return typeof value === 'string' ? value.trim() : ''
}

/**
 * @param {number} [nowMs]
 * @return {number}
 */
function finiteNow(nowMs) {
	// null/undefined are "no clock given", not 0 (Number(null) === 0).
	if (nowMs === null || nowMs === undefined || nowMs === '') {
		return Date.now()
	}
	const n = Number(nowMs)
	return Number.isFinite(n) ? n : Date.now()
}

/**
 * ISO date with optional time and optional Z / offset: the shapes the
 * collector's own reader (datetime.fromisoformat) takes.
 */
const ISO_TIME = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2})(\.\d+)?)?(?: ?(?:(Z)|([+-])(\d{2}):?(\d{2})))?)?$/i

const SOURCE_CLOCK = new Intl.DateTimeFormat('en-US', {
	timeZone: 'America/Los_Angeles',
	year: 'numeric',
	month: '2-digit',
	day: '2-digit',
	hour: '2-digit',
	minute: '2-digit',
	second: '2-digit',
	hourCycle: 'h23',
})

/**
 * Pacific wall time minus UTC at one instant.
 *
 * @param {number} ms epoch ms, whole seconds
 * @return {number}
 */
function sourceOffset(ms) {
	const p = {}
	for (const part of SOURCE_CLOCK.formatToParts(ms)) {
		p[part.type] = Number(part.value)
	}
	return Date.UTC(p.year, p.month - 1, p.day, p.hour % 24, p.minute, p.second) - ms
}

/**
 * A source time as epoch ms, or null when it is not a real calendar time.
 * Date.UTC and Date.parse roll month 13 or February 30 into a later date, so
 * the parts must read back unchanged. Offsetless times are Pacific (the
 * dispatcher host's clock, as the collector reads them), never the viewer's
 * zone.
 *
 * @param {string} value
 * @return {number|null}
 */
function sourceTime(value) {
	const match = ISO_TIME.exec(value)
	if (!match) {
		return null
	}
	const [, year, month, day, hour = '00', minute = '00', second = '00', fraction = 0, utc, sign, offHour, offMinute] = match
	const wall = Date.UTC(year, month - 1, day, hour, minute, second)
	if (new Date(wall).toISOString() !== `${year}-${month}-${day}T${hour}:${minute}:${second}.000Z`) {
		return null
	}
	const ms = wall + Math.floor(Number(fraction) * 1000)
	if (utc) {
		return ms
	}
	if (sign) {
		if (offHour > 23 || offMinute > 59) {
			return null
		}
		const offset = (Number(offHour) * 60 + Number(offMinute)) * 60 * 1000
		return sign === '-' ? ms + offset : ms - offset
	}
	// Resolve at whole-second precision, then verify the Pacific clock reads
	// back the supplied time. Neither offset can represent a spring-forward gap.
	const offset = sourceOffset(wall - sourceOffset(wall))
	const resolved = wall - offset
	return resolved + sourceOffset(resolved) === wall ? ms - offset : null
}

/**
 * Snapshot read time as epoch ms. Accepts epoch seconds, epoch ms,
 * a numeric string, or an ISO date string. Anything else is no reading.
 *
 * @param {*} value
 * @return {number|null}
 */
export function parseReadAt(value) {
	if (typeof value === 'number' && Number.isFinite(value)) {
		if (value > 1e12) {
			return value
		}
		if (value > 1e9) {
			return value * 1000
		}
		return null
	}
	if (typeof value === 'string' && value.trim()) {
		const trimmed = value.trim()
		if (/^\d+$/.test(trimmed)) {
			return parseReadAt(Number(trimmed))
		}
		return sourceTime(trimmed)
	}
	return null
}

/**
 * @param {number|null} ageMs
 * @return {string}
 */
export function formatAge(ageMs) {
	if (ageMs == null || !Number.isFinite(ageMs)) {
		return 'age unknown'
	}
	const seconds = Math.max(0, Math.floor(ageMs / 1000))
	if (seconds < 60) {
		return `${seconds}s old`
	}
	const minutes = Math.floor(seconds / 60)
	if (minutes < 60) {
		return `${minutes}m old`
	}
	const hours = Math.floor(minutes / 60)
	const rest = minutes % 60
	return rest ? `${hours}h ${rest}m old` : `${hours}h old`
}

/**
 * Age of a list row time (TFS-14 `since` / `ts`) against the clock.
 * Null when the time does not parse: the caller shows the raw text and
 * no age, never an invented one or a zero.
 *
 * @param {*} value row time as sent
 * @param {number|null} [nowMs] injectable clock (epoch ms)
 * @return {{text: string, stale: boolean}|null}
 */
export function rowAge(value, nowMs) {
	const at = parseReadAt(value)
	if (at == null) {
		return null
	}
	const age = Math.max(0, finiteNow(nowMs) - at)
	return { text: formatAge(age), stale: age > STALE_AFTER_MS }
}

/**
 * @param {object|null} step
 * @return {string}
 */
function stepLabelOf(step) {
	if (!plainObject(step)) {
		return ''
	}
	const label = text(step.label)
	if (label) {
		return label
	}
	const name = text(step.name)
	if (!name) {
		return ''
	}
	const round = typeof step.round === 'number' && Number.isFinite(step.round) ? Math.trunc(step.round) : null
	return round != null ? `${name} r${round}` : name
}

/**
 * @param {object|null} waiting
 * @return {string}
 */
function waitingTextOf(waiting) {
	if (!plainObject(waiting)) {
		return ''
	}
	const body = text(waiting.text)
	if (body) {
		return body
	}
	const kind = text(waiting.kind)
	return kind && kind !== 'none' ? kind : ''
}

/**
 * @param {*} rescue
 * @return {{rescued: boolean, text: string}}
 */
function rescueOf(rescue) {
	if (!plainObject(rescue)) {
		return { rescued: false, text: '' }
	}
	const id = text(rescue.id)
	const at = text(rescue.at) || text(rescue.time)
	const why = text(rescue.why)
	if (!id && !at && !why) {
		return { rescued: false, text: '' }
	}
	const parts = ['rescued']
	if (why) {
		parts.push(why)
	}
	if (id) {
		parts.push(id)
	}
	if (at) {
		parts.push(at)
	}
	return { rescued: true, text: parts.join(' · ') }
}

/**
 * @param {object|null} pos
 * @return {string}
 */
function queuePosOf(pos) {
	if (!plainObject(pos)) {
		return ''
	}
	const n = typeof pos.pos === 'number' && Number.isFinite(pos.pos) ? Math.trunc(pos.pos) : null
	const parts = []
	if (n != null) {
		const total = typeof pos.of === 'number' && Number.isFinite(pos.of) ? Math.trunc(pos.of) : null
		parts.push(total != null ? `${n} of ${total}` : String(n))
	}
	if (text(pos.lane)) {
		parts.push(text(pos.lane))
	}
	if (text(pos.role)) {
		parts.push(text(pos.role))
	}
	return parts.join(' · ')
}

/**
 * One snapshot slice as a card view-model, or null when the row has
 * no id or no column this board owns. Unknown columns are left out
 * rather than guessed at.
 *
 * @param {*} raw
 * @return {object|null}
 */
export function sliceCard(raw) {
	if (!plainObject(raw)) {
		return null
	}
	const id = text(raw.id)
	const column = text(raw.column)
	if (!id || !COLUMN_LABEL[column]) {
		return null
	}
	const land = plainObject(raw.land) ? raw.land : null
	const rescue = rescueOf(raw.free_rescue)
	return {
		id,
		column,
		statusLabel: COLUMN_LABEL[column],
		stepLabel: stepLabelOf(raw.step),
		waitingText: waitingTextOf(raw.waiting),
		priority: text(raw.priority),
		branch: text(raw.branch),
		repo: text(raw.repo),
		lane: plainObject(raw.queue_pos) ? text(raw.queue_pos.lane) : '',
		landState: land ? text(land.state) : '',
		queuePosText: queuePosOf(raw.queue_pos),
		rescued: rescue.rescued,
		rescueText: rescue.text,
	}
}

/**
 * Seven-column board model for the Pipeline tab.
 *
 * @param {object|null} board raw board body, or its {data} wrapper
 * @param {number} [nowMs] injectable clock for tests
 * @return {object}
 */
export function dispatchBoard(board, nowMs) {
	const now = finiteNow(nowMs)
	let src = plainObject(board) ? board : null
	if (src && !plainObject(src.dispatch) && plainObject(src.data)) {
		src = src.data
	}
	const dispatch = src && plainObject(src.dispatch) ? src.dispatch : null
	const columns = DISPATCH_COLUMNS.map((column) => ({
		id: column.id,
		label: column.label,
		cards: [],
	}))
	const noReading = {
		reported: dispatch != null,
		hasReading: false,
		stale: false,
		ageMs: null,
		ageText: 'no reading',
		readAtMs: dispatch ? parseReadAt(dispatch.read_at) : null,
		count: 0,
		truncated: dispatch ? dispatch.truncated === true : false,
		columns,
		problems: { reported: false, groups: [], open: 0, older: [], olderCount: 0 },
	}
	if (!dispatch || dispatch.read === false || !Array.isArray(dispatch.slices)) {
		return noReading
	}
	const readAtMs = parseReadAt(dispatch.read_at)
	const ageMs = readAtMs == null ? null : Math.max(0, now - readAtMs)
	const byColumn = new Map(columns.map((column) => [column.id, column.cards]))
	for (const raw of dispatch.slices) {
		const card = sliceCard(raw)
		if (card) {
			byColumn.get(card.column).push(card)
		}
	}
	const count = columns.reduce((sum, column) => sum + column.cards.length, 0)
	return {
		reported: true,
		hasReading: true,
		stale: ageMs != null && ageMs > STALE_AFTER_MS,
		ageMs,
		ageText: formatAge(ageMs),
		readAtMs,
		count,
		truncated: dispatch.truncated === true,
		columns,
		problems: buildProblems(dispatch, { card: sliceCard, parseTime: parseReadAt, now }),
	}
}
