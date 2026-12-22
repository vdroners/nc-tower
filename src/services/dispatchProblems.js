/**
 * Problem grouping for the Pipeline board (fold of wp-u6).
 *
 * A slice is a problem when its column is held or fix, or an entry in
 * alerts.items names it. The cause comes from explicit delivered text only
 * (alert kind/text, waiting kind/text, step name/label), and only when that
 * text reports the failure: naming a gate, a timeout or a quota is not enough.
 * Anything else is 'other'. A problem with no timestamp is never old.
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

const HAPPENED = '(?:hit|reached|exceeded|exhausted|expired|triggered|detected)'

/**
 * A noun in prose needs an event verb or an explicit exit report.
 * Punctuation alone can also introduce a setting such as "timeout: 30m".
 *
 * @param {string} noun regex source
 * @return {RegExp[]}
 */
function reported(noun) {
	return [
		new RegExp(`\\bexit \\d+[:,] ?(?:${noun})[.!]?$`, 'g'),
		new RegExp(`\\b(?:${noun}) (?:is |was |has been )?${HAPPENED}\\b`, 'g'),
		new RegExp(`\\b${HAPPENED} (?:the |a |its |your )?(?:${noun})\\b`, 'g'),
	]
}

/** First match wins. Match kinds as whole codes and prose as failure reports. */
const CAUSE_RULES = [
	['timeout', /^(?:(?:job|build|gate|review|test|run) )?timed? ?out$/, [
		/\btimed ?out\b/g,
		/\btimeout (?:after|at) \d/g,
		...reported('(?:(?:job|build|gate|review|test|run) )?time ?out'),
	]],
	['usage stop', /^(?:usage ?stop(?:ped)?|(?:daily |usage )?quota|(?:usage )?overage|rate limit(?:ed)?)$/, [
		/^rate limit$/g,
		/\brate limited\b/g,
		/\busage stopped\b/g,
		...reported('usage ?stop|(?:(?:daily|usage) )?quota|(?:usage )?overage|rate limit'),
	]],
	['no commits', /^no ?commits?$/, [
		/\b(?:made|produced|has|had|with) no commits?\b/g,
		/\bno commits? (?:made|produced|found|on|in|after|since)\b/g,
		...reported('no ?commits?'),
	]],
	['gate fail', /^gate ?fail(?:ed|ure)?$/, [
		/\bgate(?: r\d+)?(?: (?:verdict|result):?|:) fail[.!]?$/g,
		/\bgate(?: r\d+)?(?: verdict| result)?:? (?:has |is |was )?(?:failed|fails|fix needed)\b/g,
		/\bfailed (?:at |on |in )?(?:the |its )?(?:review |merge )?gate\b/g,
		/\bgate failure (?:on|in|at|after)\b/g,
		...reported('gate ?fail(?:ure)?'),
	]],
	['stalled', /^stall(?:ed)?$/, [
		/\bstalled\b/g,
		...reported('stall'),
	]],
]

/** Wording right before a match that says it did not happen. */
const DENIED = /(?:\b(?:not|never|no|without|if|unless)|n't)(?: (?:yet|been|the|a|it|its|has|is))* $/

function normalize(value) {
	return str(value).toLowerCase().replace(/[_\s-]+/g, ' ').trim()
}

/**
 * @param {object} raw slice
 * @param {object[]} alerts alerts naming this slice
 * @return {string}
 */
export function causeOf(raw, alerts) {
	const kinds = alerts.map((alert) => normalize(alert.kind))
	const fields = alerts.map((alert) => normalize(alert.text))
	if (obj(raw.waiting)) {
		kinds.push(normalize(raw.waiting.kind))
		fields.push(normalize(raw.waiting.text))
	}
	if (obj(raw.step)) {
		fields.push(normalize(raw.step.name), normalize(raw.step.label))
	}
	const says = (pattern) => fields.some((field) => [...field.matchAll(pattern)]
		.some((match) => !DENIED.test(field.slice(0, match.index))))
	const rule = CAUSE_RULES.find(([, code, patterns]) => kinds.some((kind) => code.test(kind)) || patterns.some(says))
	return rule ? rule[0] : 'other'
}

// Only a status or a complete affirmative statement can hide a current hold.
// Keep the optional replacement after "by" narrow so conditions stay visible.
function isSuperseded(waiting) {
	if (!obj(waiting)) {
		return false
	}
	if (str(waiting.kind).toLowerCase() === 'superseded') {
		return true
	}
	const text = str(waiting.text).replace(/\s+/g, ' ')
	return /^(?:(?:this |the )?(?:slice|job|run|hold) |it )?(?:is |was |has been )?superseded(?: by [\w./#-]+)?[.!]?$/i.test(text)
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
		const old = stamp != null && deps.now - stamp > DAY_MS
		buckets.get(causeOf(raw, named))[isSuperseded(raw.waiting) || old ? 'older' : 'open'].push(problemCard)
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
