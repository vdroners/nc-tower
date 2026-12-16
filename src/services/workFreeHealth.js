/**
 * Free-lane health view-model (TFS-3).
 *
 * Turns the optional `free_health` block of the schema-1 board into the rows
 * the Free tab renders above its route content: one per-lane health row with
 * a hold-until, a brief cap, and its current switch decision. Read-only
 * display; it never polls, never sends a command, and there is no button —
 * the page refreshes the board it is handed.
 *
 * The block is optional: a collector that omits `free_health` (or a lane
 * that omits it) shows "no reading" instead of a made-up zero, and a reading
 * older than 10 minutes shows its age and "stale". Field names follow the
 * free feed blocks in the tower-free-setup plan section 3.1; anything that
 * does not match the expected shape is skipped, never guessed.
 */

/** A reading older than this many minutes is stale. */
export const STALE_AFTER_MIN = 10

/**
 * @param {*} value any value
 * @return {object|null} the value when it is a plain object
 */
function asObject(value) {
	return value && typeof value === 'object' && !Array.isArray(value) ? value : null
}

/**
 * @param {*} value any value
 * @return {Array} the value when it is an array, else an empty array
 */
function asArray(value) {
	return Array.isArray(value) ? value : []
}

/**
 * @param {*} value number-ish
 * @return {number|null}
 */
function asNumber(value) {
	if (typeof value === 'number' && Number.isFinite(value)) {
		return value
	}
	if (typeof value === 'string' && value.trim() !== '') {
		const n = Number(value)
		if (Number.isFinite(n)) {
			return n
		}
	}
	return null
}

/**
 * @param {*} value
 * @return {string} trimmed text, or ''
 */
function asText(value) {
	return typeof value === 'string' ? value.trim() : ''
}

/**
 * ISO string (any offset), epoch seconds, or epoch ms → epoch ms.
 *
 * @param {string|number|null|undefined} value
 * @return {number|null}
 */
function toMs(value) {
	if (value == null || value === '') {
		return null
	}
	if (typeof value === 'number' && Number.isFinite(value)) {
		return value > 1e12 ? value : value * 1000
	}
	if (typeof value !== 'string') {
		return null
	}
	const ms = Date.parse(value)
	return Number.isNaN(ms) ? null : ms
}

/**
 * Age of a board timestamp, in whole minutes, as read at `nowMs`.
 *
 * @param {number|null} tsMs epoch ms of the reading
 * @param {number} nowMs epoch ms to age against
 * @return {number|null} whole minutes elapsed, floor, null when unknown
 */
export function ageMinutes(tsMs, nowMs) {
	if (tsMs == null || !Number.isFinite(nowMs)) {
		return null
	}
	const diff = Math.floor((nowMs - tsMs) / 60000)
	return diff < 0 ? 0 : diff
}

/**
 * Row text for one lane's reading age. Three distinct sentences:
 * fresh reads as "read N min ago", missing reads as "no reading", and a
 * reading at or past the 10 minute mark reads as "read N min ago — stale".
 *
 * @param {number|null} minutes whole minutes since the reading, null when absent
 * @return {string}
 */
export function ageText(minutes) {
	if (minutes == null) {
		return 'no reading'
	}
	if (minutes >= STALE_AFTER_MIN) {
		return `read ${minutes} min ago — stale`
	}
	return `read ${minutes} min ago`
}

/**
 * Switch decision for one lane, from the health block's `skip` pair: a
 * reason means the lane skipped its switch and says why; a plain
 * `skip: true` with no reason reads as "skipped" without inventing a cause.
 *
 * @param {object|null} health one lane's free_health block
 * @return {string} '' when the lane did not skip
 */
export function skipText(health) {
	const source = asObject(health)
	if (!source || source.skip !== true) {
		return ''
	}
	const reason = asText(source.reason)
	return reason ? `switch skipped: ${reason}` : 'switch skipped'
}

/**
 * Per-lane health rows for the Free tab. One row per `lanes[]` entry;
 * the disabled lanes keep their place in the list but sort after the
 * enabled lanes (enabled first, then by lane id). `free_health` is
 * optional per lane: an absent block shows "no reading", never a zero.
 *
 * @param {object|null} board raw body, or the {ok, data} wrapper
 * @param {number} [nowMs] epoch ms to age readings against (default now)
 * @return {object} view-model with `show`, `rows`, and `laneCount`
 */
export function freeHealthPanel(board, nowMs = Date.now()) {
	const src = asObject(board)
	let root = null
	if (src) {
		if (src.free_health !== undefined) {
			root = asObject(src.free_health)
		} else {
			const inner = asObject(src.data)
			root = inner ? asObject(inner.free_health) : null
		}
	}
	const lanes = root ? asArray(root.lanes) : []
	const rows = []
	for (const raw of lanes) {
		const lane = asObject(raw)
		if (!lane) {
			continue
		}
		const id = asText(lane.lane) || asText(lane.id)
		if (!id) {
			continue
		}
		const health = asObject(lane.free_health)
		const hold = health ? asText(health.hold_until) : ''
		const briefS = health ? asNumber(health.brief_cap_s) : null
		const minutes = ageMinutes(health ? toMs(health.generated_at) : null, nowMs)
		rows.push({
			id,
			enabled: lane.enabled !== false,
			model: asText(lane.model),
			health: health ? 'ok' : 'none',
			ageText: ageText(minutes),
			stale: minutes != null && minutes >= STALE_AFTER_MIN,
			holdUntil: hold,
			briefCap: briefS != null && briefS >= 0 ? `${briefS}s brief cap` : '',
			skip: skipText(health),
		})
	}
	rows.sort((a, b) => {
		if (a.enabled !== b.enabled) {
			return a.enabled ? -1 : 1
		}
		return a.id < b.id ? -1 : (a.id > b.id ? 1 : 0)
	})
	return {
		show: root !== null,
		rows,
		laneCount: rows.length,
	}
}
