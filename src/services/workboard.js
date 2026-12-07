/**
 * Work tab view-model.
 *
 * Turns the schema-1 sidecar board (GET /apps/nc_tower/tower/workboard)
 * into the sections and rows the page renders. Every string here is plain
 * text taken from the board or formatted from one of its numbers. The view
 * interpolates it. This module never builds HTML.
 *
 * Field names follow the sidecar allowlist in sidecar/workboard.py.
 */

import { get } from './api.js'

/** Stage -> section. Anything not listed is active. */
export const STAGE_SECTION = Object.freeze({
	failed: 'problems',
	fix_needed: 'problems',
	stalled: 'problems',
	orphaned: 'problems',
	building: 'active',
	gate: 'active',
	verifying: 'active',
	merge_test: 'active',
	queued: 'queued',
	held: 'queued',
	merged: 'done',
	deployed: 'done',
})

const STAGE_LABEL = Object.freeze({
	failed: 'Failed',
	fix_needed: 'Fix needed',
	stalled: 'Stalled',
	orphaned: 'Orphaned',
	building: 'Building',
	gate: 'Gate',
	verifying: 'Verifying',
	merge_test: 'Merge test',
	queued: 'Queued',
	held: 'Held',
	merged: 'Merged',
	deployed: 'Deployed',
})

/** failed and orphaned share the top rank. Higher number is less severe. */
const SEVERITY = Object.freeze({
	failed: 0,
	orphaned: 0,
	stalled: 1,
	fix_needed: 2,
})

const PROBLEM_FIELD_RANK = 3
const CLAIMED_RANK = 4
const OTHER_RANK = 5

const DAY_MS = 24 * 60 * 60 * 1000
const STALE_AFTER_S = 120
const CLAUDE_AMBER = 0.85
const CLAUDE_RED = 0.98

const HASH_RE = /^[0-9a-f]{7,40}$/
const REPO_RE = /^[A-Za-z0-9._-]+$/

const ATTEMPT_KEYS = ['kind', 'n', 'status', 'verdict', 'reason', 'run_id', 'started_at', 'ended_at']
const CHECKLIST_KEYS = ['label', 'state', 'commit']

const PACIFIC_TIME_ZONE = 'America/Los_Angeles'
const PACIFIC_CLOCK = new Intl.DateTimeFormat('en-US', {
	timeZone: PACIFIC_TIME_ZONE, weekday: 'short', hour: 'numeric', minute: '2-digit', hour12: true,
})
const PACIFIC_DIGEST_DATE = new Intl.DateTimeFormat('sv-SE', {
	timeZone: PACIFIC_TIME_ZONE, year: 'numeric', month: '2-digit', day: '2-digit',
	hour: '2-digit', minute: '2-digit',
})

/**
 * @param {object|null|undefined} board raw body, or the {ok, data} wrapper
 * @return {object|null}
 */
function asBoard(board) {
	if (!board || typeof board !== 'object' || Array.isArray(board)) {
		return null
	}
	const looksDirect = Array.isArray(board.items)
		|| Array.isArray(board.needs_sarge)
		|| board.schema != null
		|| board.generated_at != null
		|| board.slots != null
		|| board.claude != null
		|| board.queues != null
	if (looksDirect) {
		return board
	}
	if (board.data && typeof board.data === 'object' && !Array.isArray(board.data)) {
		return board.data
	}
	return board
}

/**
 * @param {unknown} value
 * @return {boolean}
 */
function plainObject(value) {
	return value != null && typeof value === 'object' && !Array.isArray(value)
}

/**
 * TU blocks the collector adds. Copy a key only when it is present and the
 * right type. Absent keys and wrong types are left out. This never invents
 * an empty list for a block the board did not carry.
 *
 * @param {object|null|undefined} board raw body, or the {ok, data} wrapper
 * @return {object}
 */
export function boardBlocks(board) {
	const src = asBoard(board)
	if (!src) {
		return {}
	}
	const out = {}
	if (Array.isArray(src.routes)) {
		out.routes = src.routes
	}
	if (Array.isArray(src.grades)) {
		out.grades = src.grades
	}
	if (plainObject(src.held_batches)) {
		out.held_batches = src.held_batches
	}
	if (Array.isArray(src.reason_groups)) {
		out.reason_groups = src.reason_groups
	}
	if (plainObject(src.cli_cost)) {
		out.cli_cost = src.cli_cost
	}
	return out
}

/**
 * @param {number} [nowMs]
 * @return {number}
 */
function finiteNow(nowMs) {
	const n = Number(nowMs)
	return Number.isFinite(n) ? n : Date.now()
}

/**
 * @param {string|number|null|undefined} value ISO time, epoch ms, or epoch seconds
 * @return {number|null}
 */
export function parseTime(value) {
	if (value == null || value === '') {
		return null
	}
	if (typeof value === 'number' && Number.isFinite(value)) {
		if (value > 1e12) {
			return value
		}
		if (value > 1e9) {
			return value * 1000
		}
		return null
	}
	if (typeof value !== 'string') {
		return null
	}
	const ms = Date.parse(value)
	return Number.isNaN(ms) ? null : ms
}

/**
 * @param {number|string|null|undefined} value
 * @return {number|null}
 */
function finiteNumber(value) {
	if (typeof value !== 'number' && (typeof value !== 'string' || !value.trim())) {
		return null
	}
	const n = Number(value)
	return Number.isFinite(n) ? n : null
}

/**
 * @param {object} item
 * @return {boolean} problem field is present and not null
 */
function hasProblem(item) {
	return item.problem != null
}

/**
 * @param {object} item
 * @return {number}
 */
function claimedCount(item) {
	const n = finiteNumber(item.claimed_unverified)
	return n == null ? 0 : n
}

/**
 * @param {object} item
 * @return {'problems'|'active'|'queued'|'done'}
 */
function sectionFor(item) {
	const stage = typeof item.stage === 'string' ? item.stage : ''
	const base = Object.prototype.hasOwnProperty.call(STAGE_SECTION, stage)
		? STAGE_SECTION[stage]
		: 'active'
	// Done rows stay in Done. A problem flag or a claimed-unverified count
	// pulls every other stage into Problems.
	if (base === 'done') {
		return 'done'
	}
	if (hasProblem(item) || claimedCount(item) > 0) {
		return 'problems'
	}
	return base
}

/**
 * @param {object} item
 * @return {number} smaller is more severe
 */
function severity(item) {
	const stage = typeof item.stage === 'string' ? item.stage : ''
	if (Object.prototype.hasOwnProperty.call(SEVERITY, stage)) {
		return SEVERITY[stage]
	}
	if (hasProblem(item)) {
		return PROBLEM_FIELD_RANK
	}
	if (claimedCount(item) > 0) {
		return CLAIMED_RANK
	}
	return OTHER_RANK
}

/**
 * last_activity_s is an age in seconds (same family as elapsed_s and age_s).
 * The oldest activity is the largest age.
 *
 * @param {object} item
 * @return {number|null}
 */
function activityAge(item) {
	return finiteNumber(item.last_activity_s)
}

/**
 * @param {object} a
 * @param {object} b
 * @return {number}
 */
function compareActivityOldestFirst(a, b) {
	const aa = activityAge(a)
	const bb = activityAge(b)
	if (aa == null && bb == null) {
		return 0
	}
	if (aa == null) {
		return 1
	}
	if (bb == null) {
		return -1
	}
	if (aa === bb) {
		return 0
	}
	return bb - aa
}

/**
 * @param {object} item
 * @return {number|null} queue position; null sorts last
 */
function queuePos(item) {
	const q = item.queue
	if (q == null || q === '') {
		return null
	}
	if (typeof q === 'number' && Number.isFinite(q)) {
		return q
	}
	if (typeof q === 'string') {
		const match = q.trim().match(/^#?\s*(\d+)\b/)
		if (match) {
			return Number(match[1])
		}
	}
	return null
}

/**
 * Newest attempt end, else an item ended_at, else started_at + elapsed_s.
 *
 * @param {object} item
 * @return {number|null}
 */
function endedMs(item) {
	let best = null
	if (Array.isArray(item.attempts)) {
		for (const attempt of item.attempts) {
			if (!attempt || typeof attempt !== 'object') {
				continue
			}
			const ms = parseTime(attempt.ended_at)
			if (ms == null) {
				continue
			}
			if (best == null || ms > best) {
				best = ms
			}
		}
	}
	if (best != null) {
		return best
	}
	const direct = parseTime(item.ended_at)
	if (direct != null) {
		return direct
	}
	const start = parseTime(item.started_at)
	const elapsed = finiteNumber(item.elapsed_s)
	if (start == null || elapsed == null || elapsed < 0) {
		return null
	}
	return start + elapsed * 1000
}

/**
 * @param {string} id
 * @return {string}
 */
function humaniseId(id) {
	if (typeof id !== 'string' || !id.trim()) {
		return ''
	}
	const parts = id.trim().split(/[-_\s]+/).filter(Boolean)
	if (!parts.length) {
		return ''
	}
	const head = /^[A-Za-z]\d+$/.test(parts[0])
		? parts[0].toUpperCase()
		: parts[0].charAt(0).toUpperCase() + parts[0].slice(1).toLowerCase()
	const rest = parts.slice(1).map((part) => part.toLowerCase())
	return [head, ...rest].join(' ')
}

/**
 * @param {object} item
 * @return {string}
 */
function titleOf(item) {
	if (typeof item.title === 'string' && item.title.trim()) {
		return item.title.trim()
	}
	return humaniseId(item.id)
}

/**
 * @param {string|null|undefined} value
 * @return {string}
 */
function text(value) {
	return typeof value === 'string' ? value : ''
}

/**
 * @param {string} stage
 * @return {string}
 */
function labelForStage(stage) {
	if (typeof stage !== 'string' || !stage.trim()) {
		return 'Active'
	}
	if (Object.prototype.hasOwnProperty.call(STAGE_LABEL, stage)) {
		return STAGE_LABEL[stage]
	}
	const words = stage.trim().split(/[-_\s]+/).filter(Boolean).map((word) => {
		if (/^[A-Za-z]\d+$/.test(word)) {
			return word.toUpperCase()
		}
		return word.charAt(0).toUpperCase() + word.slice(1).toLowerCase()
	})
	return words.join(' ') || 'Active'
}

/**
 * @param {string} stage
 * @return {string} css class token
 */
function classForStage(stage) {
	if (typeof stage !== 'string' || !stage.trim()) {
		return 'stage-active'
	}
	const slug = stage.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
	return slug ? `stage-${slug}` : 'stage-active'
}

/**
 * @param {object} item
 * @return {string} builder_label · model, skipping whichever part is missing
 */
function builderLine(item) {
	const label = typeof item.builder_label === 'string' ? item.builder_label.trim() : ''
	const model = typeof item.model === 'string' ? item.model.trim() : ''
	if (label && model) {
		return `${label} · ${model}`
	}
	return label || model || ''
}

/**
 * @param {number|string|null|undefined} seconds
 * @return {string} `27 min`, `1 h 6 min`, or an em dash
 */
function formatElapsed(seconds) {
	const n = finiteNumber(seconds)
	if (n == null || n < 0) {
		return '—'
	}
	const whole = Math.floor(n)
	const hours = Math.floor(whole / 3600)
	const minutes = Math.floor((whole % 3600) / 60)
	if (hours > 0) {
		return minutes > 0 ? `${hours} h ${minutes} min` : `${hours} h`
	}
	return `${minutes} min`
}

/**
 * @param {object} item
 * @return {'verified'|'est'}
 */
function percentKindOf(item) {
	const kind = typeof item.percent_kind === 'string' ? item.percent_kind.toLowerCase() : ''
	return kind === 'verified' ? 'verified' : 'est'
}

/**
 * @param {object} source
 * @param {Array<string>} keys
 * @return {object}
 */
function pick(source, keys) {
	const out = {}
	if (!source || typeof source !== 'object') {
		return out
	}
	for (const key of keys) {
		if (Object.prototype.hasOwnProperty.call(source, key)) {
			out[key] = source[key]
		}
	}
	return out
}

/**
 * @param {object} item
 * @return {Array<object>}
 */
function copyList(item, field, keys) {
	if (!Array.isArray(item[field])) {
		return []
	}
	const rows = []
	for (const entry of item[field]) {
		if (!entry || typeof entry !== 'object') {
			continue
		}
		rows.push(pick(entry, keys))
	}
	return rows
}

/**
 * @param {string} id
 * @return {string}
 */
function queueLabel(id) {
	if (typeof id !== 'string' || !id.trim()) {
		return 'Queue'
	}
	const trimmed = id.trim()
	if (trimmed.toLowerCase() === 'fu-queue') {
		return 'FU queue'
	}
	const words = trimmed.split(/[-_]+/).filter(Boolean).map((word, index) => {
		if (/^[A-Za-z]\d+$/.test(word)) {
			return word.toUpperCase()
		}
		if (index === 0) {
			return word.charAt(0).toUpperCase() + word.slice(1)
		}
		return word
	})
	return words.join(' ') || 'Queue'
}

/**
 * @param {object} queue
 * @return {string|null}
 */
function queueChip(queue) {
	if (!queue || typeof queue !== 'object') {
		return null
	}
	const label = queueLabel(queue.id)
	const remaining = finiteNumber(queue.remaining)
	const parts = [remaining == null ? label : `${label}: ${remaining} left`]
	if (typeof queue.current === 'string' && queue.current) {
		parts.push(`running ${queue.current}`)
	}
	if (queue.paused === true) {
		parts.push('paused')
	}
	if (queue.runner_alive === false) {
		parts.push('no runner')
	}
	return parts.join(' · ')
}

/**
 * @param {Array|undefined} queues
 * @return {Array<string>}
 */
function queueChips(queues) {
	if (!Array.isArray(queues)) {
		return []
	}
	const chips = []
	for (const queue of queues) {
		const chip = queueChip(queue)
		if (chip) {
			chips.push(chip)
		}
	}
	return chips
}

/** Format a timestamp in Pacific time, independent of the viewer's time zone. */
export function formatReset(value) {
	// Reset stamps from the board are offset-aware. Preserve legacy display text.
	if (typeof value === 'string' && !/(?:Z|[+-]\d{2}:\d{2})$/i.test(value)) {
		return value.trim() || null
	}
	const ms = parseTime(value)
	if (ms == null) {
		return null
	}
	const parts = PACIFIC_CLOCK.formatToParts(ms)
	const getPart = (type) => parts.find((part) => part.type === type).value
	return `${getPart('weekday')} ${getPart('hour')}:${getPart('minute')} ${getPart('dayPeriod')} PT`
}

/** Legacy digest filenames carry a Pacific civil time without an offset. */
export function digestAge(value, nowMs) {
	let ms = parseTime(value)
	if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(value)) {
		const candidates = ['-07:00', '-08:00'].map((offset) => Date.parse(value.replace(' ', 'T') + offset))
		const matching = candidates.filter((candidate) => Number.isFinite(candidate)
			&& PACIFIC_DIGEST_DATE.format(candidate) === value)
		ms = matching.length === 1 ? matching[0] : null
	}
	return ms == null || ms > nowMs ? null : Math.floor((nowMs - ms) / 1000)
}

/**
 * @param {number|null} sevenDay weekly utilisation, 0..1
 * @return {'ok'|'amber'|'red'|null}
 */
function claudeLevel(sevenDay) {
	if (sevenDay == null) {
		return null
	}
	if (sevenDay >= CLAUDE_RED) {
		return 'red'
	}
	if (sevenDay >= CLAUDE_AMBER) {
		return 'amber'
	}
	return 'ok'
}

/**
 * @param {object|undefined} claude
 * @return {{fiveHour: number|null, sevenDay: number|null, resetText: string, ageText: string, level: string|null}}
 */
function claudeInfo(claude) {
	const empty = {
		fiveHour: null,
		sevenDay: null,
		resetText: '—',
		ageText: '—',
		level: null,
	}
	if (!claude || typeof claude !== 'object') {
		return empty
	}
	const resets = claude.resets && typeof claude.resets === 'object' ? claude.resets : {}
	const resetRaw = typeof resets.seven_day === 'string' && resets.seven_day
		? resets.seven_day
		: (typeof resets.five_hour === 'string' ? resets.five_hour : '')
	const formatted = resetRaw ? formatReset(resetRaw) : ''
	return {
		fiveHour: finiteNumber(claude.five_hour),
		sevenDay: finiteNumber(claude.seven_day),
		resetText: formatted || '—',
		ageText: formatElapsed(claude.age_s),
		level: claudeLevel(finiteNumber(claude.seven_day)),
		...(claude.stale === true ? { stale: true } : {}),
	}
}

/**
 * @param {object|undefined} slots
 * @return {string}
 */
function slotsText(slots) {
	if (!slots || typeof slots !== 'object') {
		return '—'
	}
	const used = 'builders_used' in slots ? slots.builders_used : slots.used
	const max = 'builders_max' in slots ? slots.builders_max : slots.max
	return `${finiteNumber(used) ?? '—'}/${finiteNumber(max) ?? '—'}`
}

/**
 * @param {object} board
 * @param {number} nowMs
 * @return {number|null} seconds since generated_at; 0 when the stamp is in the future
 */
function generatedAgeS(board, nowMs) {
	const ms = parseTime(board.generated_at)
	if (ms == null) {
		return null
	}
	const age = Math.floor((nowMs - ms) / 1000)
	return age < 0 ? 0 : age
}

/**
 * @param {object} board
 * @return {number}
 */
function problemCount(board) {
	if (!Array.isArray(board.items)) {
		return 0
	}
	let count = 0
	for (const item of board.items) {
		if (item && typeof item === 'object' && sectionFor(item) === 'problems') {
			count += 1
		}
	}
	return count
}

/**
 * @param {object} event
 * @return {string}
 */
function eventType(event) {
	const raw = event.type || event.kind || event.event
	return typeof raw === 'string' ? raw.trim().toLowerCase() : ''
}

/**
 * @param {object} event
 * @return {boolean}
 */
function closesQuestion(event) {
	const type = eventType(event)
	if (type === 'answer' || type === 'answered' || type === 'withdraw' || type === 'withdrawn') {
		return true
	}
	if (event.withdrawn === true) {
		return true
	}
	if (event.withdrawn_at != null && event.withdrawn_at !== '') {
		return true
	}
	if (typeof event.withdraw === 'string' && event.withdraw) {
		return true
	}
	if (typeof event.source === 'string' && /withdraw/i.test(event.source)) {
		return true
	}
	if (event.answer != null) {
		return true
	}
	if (event.answered_at != null && event.answered_at !== '') {
		return true
	}
	return false
}

/**
 * @param {object} event
 * @return {boolean}
 */
function isAsk(event) {
	const type = eventType(event)
	if (type === 'answer' || type === 'answered' || type === 'withdraw' || type === 'withdrawn') {
		return false
	}
	if (type === 'ask' || type === 'question') {
		return true
	}
	if (type) {
		return false
	}
	return event.question != null || event.options != null || event.asked_at != null
}

/**
 * Move the recommended option to the front. rec may be the option text or an index.
 *
 * @param {object} event
 * @return {{options: Array<string>, rec: string|null}}
 */
function orderOptions(event) {
	const options = []
	if (Array.isArray(event.options)) {
		for (const option of event.options) {
			if (typeof option === 'string') {
				options.push(option)
			}
		}
	}
	const rec = event.rec
	if (typeof rec === 'number' && rec >= 0 && rec < options.length) {
		const [picked] = options.splice(rec, 1)
		options.unshift(picked)
		return { options, rec: picked }
	}
	if (typeof rec === 'string' && rec) {
		const index = options.indexOf(rec)
		if (index > 0) {
			options.splice(index, 1)
			options.unshift(rec)
			return { options, rec }
		}
		if (index === 0) {
			return { options, rec }
		}
	}
	return { options, rec: null }
}

/**
 * @param {object} event
 * @return {object}
 */
function toAskRow(event, isAlert) {
	const ordered = orderOptions(event)
	return {
		id: event.id == null ? '' : String(event.id),
		item: typeof event.item === 'string' ? event.item : '',
		question: text(event.question),
		options: ordered.options,
		rec: ordered.rec,
		askedAt: text(event.asked_at),
		source: text(event.source),
		...(isAlert ? {
			since: formatReset(event.since),
			alert: text(event.text),
			severity: event.severity === 'error' ? 'crit' : 'warn',
			sinceRaw: event.since == null ? null : event.since,
		} : {}),
	}
}

/**
 * Open asks only. An answer or a withdraw for the same id hides the ask.
 *
 * @param {Array|undefined} list
 * @return {Array<object>}
 */
export function needsSargeRows(list) {
	if (!Array.isArray(list)) {
		return []
	}
	const events = list.filter((event) => event && typeof event === 'object')
	const closed = new Set()
	for (const event of events) {
		if (event.id != null && closesQuestion(event)) {
			closed.add(String(event.id))
		}
	}
	const rows = []
	const seen = new Set()
	for (const event of events) {
		const isAlert = !eventType(event) && Boolean(text(event.text).trim())
		if ((!isAlert && !isAsk(event)) || closesQuestion(event)) {
			continue
		}
		const id = event.id == null ? null : String(event.id)
		if (id != null && (closed.has(id) || seen.has(id))) {
			continue
		}
		if (id != null) {
			seen.add(id)
		}
		rows.push(toAskRow(event, isAlert))
	}
	return rows
}

/**
 * @return {{needsSarge: Array, problems: Array, active: Array, queued: Array, done: Array}}
 */
function emptySections() {
	return {
		needsSarge: [],
		problems: [],
		active: [],
		queued: [],
		done: [],
	}
}

/**
 * Fetch the schema-1 board. The body is returned unchanged.
 *
 * @return {Promise<object>}
 */
export async function fetchBoard() {
	return get('/tower/workboard')
}

/**
 * One card. Missing title falls back to a humanised id.
 *
 * @param {object} item
 * @return {object}
 */
export function toRow(item) {
	const src = item && typeof item === 'object' ? item : {}
	const stage = typeof src.stage === 'string' ? src.stage : ''
	const percent = finiteNumber(src.percent)
	const reason = text(src.reason) || text(src.problem)
	return {
		id: text(src.id),
		title: titleOf(src),
		why: text(src.why),
		...(reason ? { reason } : {}),
		stageLabel: labelForStage(stage),
		stageClass: classForStage(stage),
		builderLine: builderLine(src),
		...pick(src, ['family', 'effort', 'account', 'tokens']),
		...(src.review_age_s != null ? { reviewAge: formatElapsed(src.review_age_s) } : {}),
		...('cost_usd' in src ? { cost: finiteNumber(src.cost_usd) } : {}),
		branch: text(src.branch),
		percent,
		percentKind: percentKindOf(src),
		claimedUnverified: claimedCount(src),
		now: text(src.now),
		elapsedText: formatElapsed(src.elapsed_s),
		verdict: text(src.verdict),
		queueText: src.queue == null || src.queue === '' ? '' : (typeof src.queue === 'string' ? src.queue : String(src.queue)),
		attempts: copyList(src, 'attempts', ATTEMPT_KEYS),
		checklist: copyList(src, 'checklist', CHECKLIST_KEYS),
	}
}

/**
 * Group the board into the five page sections.
 *
 * Problems: severity, then oldest activity first (largest last_activity_s).
 * Active: oldest activity first. Queued: queue position, null last.
 * Done: newest end first, and only the last 24 h when the end time is known.
 *
 * @param {object|null} board
 * @param {number} [nowMs]
 * @return {{needsSarge: Array, problems: Array, active: Array, queued: Array, done: Array}}
 */
export function buildSections(board, nowMs) {
	const sections = emptySections()
	const src = asBoard(board)
	if (!src) {
		return sections
	}
	const now = finiteNow(nowMs)
	sections.needsSarge = needsSargeRows(src.needs_sarge)
	const buckets = {
		problems: [],
		active: [],
		queued: [],
		done: [],
	}
	const items = Array.isArray(src.items) ? src.items : []
	for (const item of items) {
		if (!item || typeof item !== 'object') {
			continue
		}
		buckets[sectionFor(item)].push(item)
	}
	buckets.problems.sort((a, b) => {
		const rank = severity(a) - severity(b)
		return rank || compareActivityOldestFirst(a, b)
	})
	buckets.active.sort(compareActivityOldestFirst)
	buckets.queued.sort((a, b) => {
		const pa = queuePos(a)
		const pb = queuePos(b)
		if (pa == null && pb == null) {
			return 0
		}
		if (pa == null) {
			return 1
		}
		if (pb == null) {
			return -1
		}
		return pa - pb
	})
	// Drop a finished row only when its end is known and older than 24 h.
	const done = buckets.done.filter((item) => {
		const ended = endedMs(item)
		if (ended == null) {
			return true
		}
		return now - ended <= DAY_MS
	})
	done.sort((a, b) => {
		const ea = endedMs(a)
		const eb = endedMs(b)
		if (ea == null && eb == null) {
			return 0
		}
		if (ea == null) {
			return 1
		}
		if (eb == null) {
			return -1
		}
		return eb - ea
	})
	sections.problems = buckets.problems.map(toRow)
	sections.active = buckets.active.map(toRow)
	sections.queued = buckets.queued.map(toRow)
	sections.done = done.map(toRow)
	return sections
}

/**
 * Finite number for a quota or a cooldown. A boolean is not a number.
 *
 * @param {*} value
 * @return {number|null}
 */
function finiteQuota(value) {
	if (typeof value === 'boolean' || value == null || value === '') {
		return null
	}
	const n = typeof value === 'number' ? value : Number(value)
	return Number.isFinite(n) ? n : null
}

/**
 * Chips when the board has no freetier object. Counts stay 0. The text
 * chips stay empty so a missing block is not shown as a measured 0/0.
 *
 * @return {object}
 */
function emptyFreetierChips() {
	return {
		orRemaining: null,
		orLimit: null,
		orText: 'OR —',
		cooldownCount: 0,
		trialCount: 0,
		laneBusy: 0,
		laneTotal: 0,
		freeLine: 'Free — · OR —',
	}
}

/**
 * ftq treats a missing enabled key as on. An explicit false or null is off.
 *
 * @param {object} lane
 * @return {boolean}
 */
function laneEnabled(lane) {
	if (!Object.prototype.hasOwnProperty.call(lane, 'enabled')) {
		return true
	}
	return lane.enabled === true
}

/**
 * @param {number|null} remaining
 * @param {number|null} limit
 * @return {string}
 */
function orChip(remaining, limit) {
	if (remaining == null || limit == null) {
		return 'OR —'
	}
	return `OR ${remaining}/${limit}`
}

/**
 * Header chips for the optional schema-1 freetier object.
 *
 * Paid slot text stays on board.slots. This never reads paid_slots or paid_max.
 * A cooldown counts only while remaining_s is greater than 0.
 * laneTotal is enabled lanes. laneBusy is lanes whose status is building
 * or reviewing. trialCount is enabled lanes with trial true.
 *
 * @param {object|null|undefined} board raw body, or the {ok, data} wrapper
 * @return {object}
 */
export function freetierInfo(board) {
	const src = asBoard(board)
	const ft = src && src.freetier
	if (!ft || typeof ft !== 'object' || Array.isArray(ft)) {
		return emptyFreetierChips()
	}
	const orRemaining = finiteQuota(ft.or_remaining)
	const orLimit = finiteQuota(ft.or_limit)
	const text = orChip(orRemaining, orLimit)

	let cooldownCount = 0
	if (Array.isArray(ft.cooldowns)) {
		for (const row of ft.cooldowns) {
			if (!row || typeof row !== 'object' || Array.isArray(row)) {
				continue
			}
			const remaining = finiteQuota(row.remaining_s)
			if (remaining != null && remaining > 0) {
				cooldownCount += 1
			}
		}
	}

	let trialCount = 0
	let laneBusy = 0
	let laneTotal = 0
	if (Array.isArray(ft.lanes)) {
		for (const lane of ft.lanes) {
			if (!lane || typeof lane !== 'object' || Array.isArray(lane)) {
				continue
			}
			if (laneEnabled(lane)) {
				laneTotal += 1
				if (lane.trial === true) {
					trialCount += 1
				}
			}
			const status = typeof lane.status === 'string' ? lane.status.trim().toLowerCase() : ''
			if (status === 'building' || status === 'reviewing') {
				laneBusy += 1
			}
		}
	}

	return {
		orRemaining,
		orLimit,
		orText: text,
		cooldownCount,
		trialCount,
		laneBusy,
		laneTotal,
		freeLine: `Free ${laneBusy}/${laneTotal} busy · ${text}`,
	}
}

/**
 * Header strip: slots, Claude weekly level, data age, queue chips, problem count,
 * and free-tier chips. stale when generated_at is missing or older than 120 s.
 *
 * @param {object|null} board
 * @param {number} [nowMs]
 * @return {object}
 */
export function headerInfo(board, nowMs) {
	const now = finiteNow(nowMs)
	const src = asBoard(board)
	const free = freetierInfo(src)
	if (!src) {
		return {
			slotsText: '—',
			claude: {
				fiveHour: null,
				sevenDay: null,
				resetText: '—',
				ageText: '—',
				level: null,
			},
			dataAgeS: null,
			stale: true,
			queueChips: [],
			problemCount: 0,
			...free,
		}
	}
	const age = generatedAgeS(src, now)
	const slots = src.slots || {}
	const slotDetails = [
		['Reviews', slots.reviews],
		['Merge tests', slots.merge_tests],
		['Free lanes', slots.free_lanes_running],
	].filter(([, count]) => finiteNumber(count) != null)
		.map(([label, count]) => `${label} ${count}`)
	return {
		slotsText: slotsText(src.slots),
		slotDetails,
		hasClaudeProfiles: Boolean(src.claude && src.claude.profiles),
		claude: claudeInfo(src.claude),
		dataAgeS: age,
		stale: board.stale === true || src.stale === true || age == null || age > STALE_AFTER_S,
		queueChips: queueChips(src.queues),
		problemCount: problemCount(src),
		...free,
		// After the header fields so a block cannot replace slotsText.
		...boardBlocks(src),
	}
}

/**
 * Checklist drill-down state.
 *
 * done: state verified (or done) and a commit hash [0-9a-f]{7,40}.
 * claimed: done / claimed / verified without that hash.
 * pending and dropped pass through.
 *
 * @param {object} row checklist entry
 * @return {'done'|'claimed'|'pending'|'dropped'}
 */
export function checklistRowState(row) {
	if (!row || typeof row !== 'object') {
		return 'pending'
	}
	const state = typeof row.state === 'string' ? row.state.trim().toLowerCase() : ''
	if (state === 'dropped' || state === 'drop') {
		return 'dropped'
	}
	if (state === 'pending' || state === '') {
		return 'pending'
	}
	const commit = typeof row.commit === 'string' ? row.commit : ''
	const verifiedCommit = HASH_RE.test(commit)
	if ((state === 'verified' || state === 'done') && verifiedCommit) {
		return 'done'
	}
	if (state === 'verified' || state === 'done' || state === 'claimed' || state === 'claimed_unverified') {
		return 'claimed'
	}
	return 'pending'
}

/**
 * GitHub commit link. Null unless both hash and repo match the allowlist.
 *
 * @param {string} hash
 * @param {string} repo
 * @return {string|null}
 */
export function commitUrl(hash, repo) {
	if (typeof hash !== 'string' || typeof repo !== 'string') {
		return null
	}
	if (!HASH_RE.test(hash) || !REPO_RE.test(repo)) {
		return null
	}
	return `https://github.com/vdroners/${repo}/commit/${hash}`
}

export default {
	STAGE_SECTION,
	fetchBoard,
	toRow,
	buildSections,
	headerInfo,
	boardBlocks,
	freetierInfo,
	checklistRowState,
	commitUrl,
}
