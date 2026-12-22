/**
 * Problem grouping for the Pipeline board (fold of wp-u6).
 *
 * A slice is a problem when its column is held or fix, or an entry in
 * alerts.items names it. The cause comes from explicit delivered text only
 * (alert kind/text, waiting kind/text, step name/label); anything else
 * is 'other'. A problem with no timestamp is never old.
 */

export const CAUSE_ORDER = Object.freeze([
	'usage stop',
	'no commits',
	'gate fail',
	'stalled',
	'timeout',
	'other',
])

export const DAY_MS = 24 * 60 * 60 * 1000

function str(value) {
	return typeof value === 'string' ? value.trim() : ''
}

function obj(value) {
	return value != null && typeof value === 'object' && !Array.isArray(value)
}

/**
 * @param {string} blob lower-cased explicit text
 * @return {string}
 */
export function causeFromText(blob) {
	if (/timed?\s*out|\btimeout\b/.test(blob)) {
		return 'timeout'
	}
	if (/usage[ _-]?stop|rate limit|quota|overage/.test(blob)) {
		return 'usage stop'
	}
	if (/no[ _-]commits?/.test(blob)) {
		return 'no commits'
	}
	if (/gate[ _-]?fail|\bgate\b/.test(blob)) {
		return 'gate fail'
	}
	if (/stall/.test(blob)) {
		return 'stalled'
	}
	return 'other'
}

/**
 * @param {object} raw slice
 * @param {object[]} alerts alerts naming this slice
 * @return {string}
 */
export function causeOf(raw, alerts) {
	const parts = []
	for (const alert of alerts) {
		parts.push(str(alert.kind), str(alert.text))
	}
	if (obj(raw.waiting)) {
		parts.push(str(raw.waiting.kind), str(raw.waiting.text))
	}
	if (obj(raw.step)) {
		parts.push(str(raw.step.name), str(raw.step.label))
	}
	return causeFromText(parts.join(' ').toLowerCase())
}

/**
 * @param {object} dispatch dispatch block with a slices array
 * @param {{card: Function, parseTime: Function, now: number}} deps
 * @return {object}
 */
export function buildProblems(dispatch, deps) {
	// Delivered shape (TFS-14): {read, items}. An unread list names no slice.
	const list = obj(dispatch.alerts) && dispatch.alerts.read === true ? dispatch.alerts.items : null
	const alerts = Array.isArray(list) ? list.filter(obj) : []
	const byId = new Map()
	for (const alert of alerts) {
		const id = str(alert.slice)
		if (id) {
			if (!byId.has(id)) {
				byId.set(id, [])
			}
			byId.get(id).push(alert)
		}
	}
	const buckets = new Map(CAUSE_ORDER.map((cause) => [cause, { open: [], older: [] }]))
	for (const raw of dispatch.slices) {
		if (!obj(raw)) {
			continue
		}
		const id = str(raw.id)
		const column = str(raw.column)
		const named = byId.get(id) || []
		if (!id || !(column === 'held' || column === 'fix' || named.length)) {
			continue
		}
		const card = deps.card(raw)
		if (!card) {
			continue
		}
		const alertText = named.map((alert) => str(alert.text)).filter(Boolean).join(' · ')
		const problemCard = alertText ? { ...card, alertText } : card
		let stamp = null
		for (const alert of named) {
			const t = deps.parseTime(alert.ts)
			if (t != null && (stamp == null || t > stamp)) {
				stamp = t
			}
		}
		if (stamp == null && obj(raw.free_rescue)) {
			stamp = deps.parseTime(raw.free_rescue.at)
		}
		const waiting = obj(raw.waiting) ? `${str(raw.waiting.kind)} ${str(raw.waiting.text)}` : ''
		const superseded = /superseded/i.test(waiting)
		const old = stamp != null && deps.now - stamp > DAY_MS
		buckets.get(causeOf(raw, named))[superseded || old ? 'older' : 'open'].push(problemCard)
	}
	const groups = []
	const older = []
	let open = 0
	for (const cause of CAUSE_ORDER) {
		const bucket = buckets.get(cause)
		older.push(...bucket.older.map((card) => ({ ...card, cause })))
		if (bucket.open.length) {
			groups.push({ cause, count: bucket.open.length, cards: bucket.open })
			open += bucket.open.length
		}
	}
	return { reported: true, groups, open, older, olderCount: older.length }
}
