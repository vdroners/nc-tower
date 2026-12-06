/**
 * Free route tab view-model (WP-U5).
 *
 * Turns the optional `freetier` block of the schema-1 board into the rows the
 * Free route tab renders: the tier ranking (disabled lanes collapsed), the
 * per-model testing progress, reset countdowns, the cascade event log, the
 * auto-merge feed, and the catalog / OpenRouter quota line. The cascade
 * ladder drawing itself is WP-U5b and mounts into the tab's reserved slot.
 *
 * Every sub-block is optional: an older collector may omit `tiers`,
 * `testing`, `timeouts`, `resets`, `cascade`, or `automerge`, and each
 * absence hides its own panel (or shows "Not reported yet") instead of
 * throwing or showing a fake zero. Field names follow the freetier blocks in
 * docs/plans/work-page-redesign.md section 4.1; anything that does not match
 * the expected shape is skipped, never guessed.
 */

import { formatReset } from './workboard.js'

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
 * A board timestamp as a Pacific label; the raw text when it will not parse.
 *
 * @param {string|number|null|undefined} value
 * @return {string}
 */
function timeLabel(value) {
	const ms = toMs(value)
	if (ms != null) {
		const formatted = formatReset(ms)
		if (formatted) {
			return formatted
		}
	}
	return asText(value)
}

/**
 * `timeout_until` (tier rows) or `until` (timeout rows) → PT label.
 *
 * @param {object|null} source row-like object
 * @return {string} '' when the row carries no end time
 */
function timeoutLabel(source) {
	if (!source) {
		return ''
	}
	const raw = source.timeout_until != null ? source.timeout_until : source.until
	if (raw == null) {
		return ''
	}
	return timeLabel(raw)
}

/**
 * Primary status chip key: disabled beats timeout beats probation; otherwise
 * the collector's own status word stands.
 *
 * @param {object} tier raw tier row
 * @param {string} timeoutText PT end-time label, '' when none
 * @return {string}
 */
function tierStatusKey(tier, timeoutText) {
	if (tier.enabled === false) {
		return 'disabled'
	}
	if (timeoutText) {
		return 'timeout'
	}
	if (tier.probation === true || tier.state === 'probation') {
		return 'probation'
	}
	return asText(tier.status) || asText(tier.state) || 'idle'
}

/**
 * Human text for a status key.
 *
 * @param {string} key status key
 * @param {string} timeoutText PT end-time label, '' when none
 * @return {string}
 */
function tierStatusText(key, timeoutText) {
	if (key === 'timeout') {
		return `timeout until ${timeoutText}`
	}
	return key
}

/**
 * Pass rate cell: a 0..1 rate as a percent, a larger rate as given, else the
 * passes/jobs pair, else an em dash. Never invents a rate.
 *
 * @param {object} tier raw tier row
 * @return {string}
 */
function rateText(tier) {
	const rate = asNumber(tier.rate)
	if (rate != null && rate >= 0) {
		return `${Math.round(rate <= 1 ? rate * 100 : rate)}%`
	}
	const passes = asNumber(tier.passes)
	const jobs = asNumber(tier.jobs)
	if (passes != null && jobs != null && jobs > 0) {
		return `${passes} / ${jobs}`
	}
	return '—'
}

/**
 * Tier ranking rows, sorted by rank (rank 1 first). `freetier.timeouts[]`
 * entries are merged onto matching lanes so a timeout or probe state shows
 * even when the tier row itself does not carry it.
 *
 * @param {object|null} freetier the board's freetier block
 * @return {Array<object>} rows for the ranking table
 */
export function tierRows(freetier) {
	const source = asObject(freetier)
	if (!source) {
		return []
	}
	const timeoutByLane = new Map()
	for (const raw of asArray(source.timeouts)) {
		const entry = asObject(raw)
		const lane = entry ? asText(entry.lane) : ''
		if (lane) {
			timeoutByLane.set(lane, entry)
		}
	}
	const rows = []
	for (const raw of asArray(source.tiers)) {
		const tier = asObject(raw)
		if (!tier) {
			continue
		}
		const lane = asText(tier.lane) || asText(tier.id)
		if (!lane) {
			continue
		}
		const timeoutEntry = timeoutByLane.get(lane) || null
		const timeoutText = timeoutLabel(tier) || (timeoutEntry ? timeoutLabel(timeoutEntry) : '')
		const statusKey = tierStatusKey(tier, timeoutText)
		const rank = asNumber(tier.rank)
		rows.push({
			lane,
			model: asText(tier.model),
			rank: rank == null ? rows.length + 1 : rank,
			rate: rateText(tier),
			enabled: tier.enabled !== false,
			statusKey,
			status: tierStatusText(statusKey, timeoutText),
			probePending: tier.probe_pending === true || (timeoutEntry ? timeoutEntry.probe_pending === true : false),
		})
	}
	rows.sort((a, b) => a.rank - b.rank)
	return rows
}

/**
 * `6 pass · 2 fail` style text; an em dash when neither is reported.
 *
 * @param {number|null} passes
 * @param {number|null} fails
 * @return {string}
 */
function passFailText(passes, fails) {
	const parts = []
	if (passes != null) {
		parts.push(`${passes} pass`)
	}
	if (fails != null) {
		parts.push(`${fails} fail`)
	}
	return parts.length > 0 ? parts.join(' · ') : '—'
}

/**
 * Distance phrases from `testing[].distance`: remaining jobs to rank,
 * remaining failures to a timeout, and remaining 7-day timeouts to disabled.
 * A null or non-positive distance is not applicable and is left out.
 *
 * @param {object|null} distance
 * @return {Array<string>}
 */
function distancePhrases(distance) {
	if (!distance) {
		return []
	}
	const phrases = []
	const toRanked = asNumber(distance.to_ranked)
	const toTimeout = asNumber(distance.to_timeout)
	const toDisabled = asNumber(distance.to_disabled)
	if (toRanked != null && toRanked > 0) {
		phrases.push(`${toRanked} more jobs to rank`)
	}
	if (toTimeout != null && toTimeout > 0) {
		phrases.push(`${toTimeout} more fail to timeout`)
	}
	if (toDisabled != null && toDisabled > 0) {
		phrases.push(`${toDisabled} more timeout in 7 d to disable`)
	}
	return phrases
}

/**
 * Per-model testing progress rows (plan r3). One row per
 * `freetier.testing[]` entry; absent block → empty list, not an error.
 *
 * @param {object|null} freetier the board's freetier block
 * @return {Array<object>}
 */
export function testingRows(freetier) {
	const source = asObject(freetier)
	if (!source) {
		return []
	}
	const rows = []
	for (const raw of asArray(source.testing)) {
		const entry = asObject(raw)
		if (!entry) {
			continue
		}
		const lane = asText(entry.lane) || asText(entry.id)
		const model = asText(entry.model)
		if (!lane && !model) {
			continue
		}
		const done = asNumber(entry.jobs_done)
		const target = asNumber(entry.jobs_target)
		rows.push({
			lane: lane || model,
			model,
			state: asText(entry.state) || 'testing',
			progress: done != null && target != null ? `${done} / ${target}` : '',
			passFailText: passFailText(asNumber(entry.passes), asNumber(entry.fails)),
			phrases: distancePhrases(asObject(entry.distance)),
			probePending: entry.probe_pending === true,
			probeJob: asText(entry.probe_job),
			timeoutText: timeoutLabel(entry),
		})
	}
	return rows
}

/**
 * Cascade events, oldest trimmed, newest last, as readable log rows. The
 * drawing is WP-U5b; this list is the text log of the same events.
 *
 * @param {object|null} freetier the board's freetier block
 * @param {number} [limit] keep the last N events (default 20)
 * @return {Array<object>}
 */
export function cascadeRows(freetier, limit = 20) {
	const source = asObject(freetier)
	if (!source) {
		return []
	}
	const rows = []
	for (const raw of asArray(source.cascade)) {
		const entry = asObject(raw)
		if (!entry) {
			continue
		}
		const event = asText(entry.event) || asText(entry.action)
		const lane = asText(entry.lane)
		if (!event && !lane) {
			continue
		}
		const action = asText(entry.action)
		const job = asText(entry.job)
		const reason = asText(entry.reason)
		const mode = entry.waited === true || action === 'wait'
			? 'waited'
			: (action === 'handoff' ? 'handed off' : '')
		const parts = [
			timeLabel(entry.t),
			event,
			lane,
			job ? `job ${job}` : '',
			reason,
			mode,
		]
		rows.push({
			key: `cascade-${rows.length}`,
			event,
			action,
			lane,
			job,
			reason,
			waited: entry.waited === true,
			at: timeLabel(entry.t),
			text: parts.filter(Boolean).join(' · '),
		})
	}
	return rows.slice(-limit)
}

/**
 * Auto-merge feed rows. Reads `freetier.automerge[]` when the collector
 * provides it, else derives the feed from cascade rows whose action is
 * `automerge`. Bounded at the last 20.
 *
 * @param {object|null} freetier the board's freetier block
 * @return {Array<object>}
 */
export function automergeRows(freetier) {
	const source = asObject(freetier)
	if (!source) {
		return []
	}
	const explicit = []
	for (const raw of asArray(source.automerge)) {
		const entry = asObject(raw)
		if (!entry) {
			continue
		}
		const id = asText(entry.id) || asText(entry.job)
		if (!id) {
			continue
		}
		explicit.push({
			id,
			at: timeLabel(entry.at),
			text: [id, asText(entry.result) || 'merged', timeLabel(entry.at)].filter(Boolean).join(' · '),
		})
	}
	if (explicit.length > 0) {
		return explicit.slice(-20)
	}
	const derived = []
	for (const row of cascadeRows(source, 500)) {
		if (row.action !== 'automerge') {
			continue
		}
		const id = row.job || row.lane
		derived.push({ id, at: row.at, text: [id, 'merged', row.at].filter(Boolean).join(' · ') })
	}
	return derived.slice(-20)
}

/**
 * Reset rows for the countdown strip. `resets[]` entries carry a server
 * `until` the tab counts down from; legacy `cooldowns[]` entries only carry
 * a board-time `remaining_s` and are shown as a static span.
 *
 * @param {object|null} freetier the board's freetier block
 * @return {Array<object>}
 */
export function resetRows(freetier) {
	const source = asObject(freetier)
	if (!source) {
		return []
	}
	const rows = []
	for (const raw of asArray(source.resets)) {
		const entry = asObject(raw)
		if (!entry) {
			continue
		}
		const label = asText(entry.provider) || asText(entry.id)
		if (!label) {
			continue
		}
		rows.push({
			key: `${label}-reset-${rows.length}`,
			label,
			kind: asText(entry.kind),
			untilMs: toMs(entry.until),
			remainingS: asNumber(entry.remaining_s),
			source: asText(entry.source),
		})
	}
	for (const raw of asArray(source.cooldowns)) {
		const entry = asObject(raw)
		if (!entry) {
			continue
		}
		const label = asText(entry.id)
		const remainingS = asNumber(entry.remaining_s)
		if (!label || remainingS == null || remainingS <= 0) {
			continue
		}
		rows.push({
			key: `${label}-cooldown-${rows.length}`,
			label,
			kind: 'cooldown',
			untilMs: null,
			remainingS,
			source: '',
		})
	}
	return rows
}

/**
 * Catalog summary counts, or null when the board has no catalog block.
 *
 * @param {object|null} freetier the board's freetier block
 * @return {object|null}
 */
export function catalogSummary(freetier) {
	const catalog = asObject(freetier && freetier.catalog)
	if (!catalog) {
		return null
	}
	const count = (value) => asArray(value).filter((item) => asText(item) !== '').length
	const ageS = asNumber(catalog.age_s)
	return {
		newCount: count(catalog.new),
		deadCount: count(catalog.dead),
		disabledCount: count(catalog.disabled),
		proposedCount: count(catalog.proposed),
		ageS: ageS == null ? null : Math.max(0, ageS),
	}
}

/**
 * OpenRouter quota chip text, or the em-dash form when either side is absent.
 *
 * @param {object|null} freetier the board's freetier block
 * @return {string}
 */
export function orQuotaText(freetier) {
	const source = asObject(freetier)
	const remaining = source == null ? null : asNumber(source.or_remaining)
	const limit = source == null ? null : asNumber(source.or_limit)
	if (remaining == null || limit == null) {
		return 'OR —'
	}
	return `OR ${remaining}/${limit}`
}

/**
 * Span text for ages and static cooldowns: `45s`, `12 min`, `1 h 6 min`.
 *
 * @param {number|string|null|undefined} seconds
 * @return {string} '' when the input is not a usable span
 */
export function spanText(seconds) {
	const n = asNumber(seconds)
	if (n == null || n < 0) {
		return ''
	}
	const whole = Math.floor(n)
	if (whole < 60) {
		return `${whole}s`
	}
	const minutes = Math.floor(whole / 60)
	const hours = Math.floor(minutes / 60)
	if (hours > 0) {
		return minutes % 60 > 0 ? `${hours} h ${minutes % 60} min` : `${hours} h`
	}
	return `${minutes} min`
}

/**
 * Countdown text for the 1 s ticker: `1h 4m 9s`, `4m 9s`, `9s`.
 *
 * @param {number|string|null|undefined} seconds
 * @return {string} '0s' once the countdown has run out
 */
export function countdownText(seconds) {
	const n = asNumber(seconds)
	if (n == null || n <= 0) {
		return '0s'
	}
	const whole = Math.floor(n)
	const hours = Math.floor(whole / 3600)
	const minutes = Math.floor((whole % 3600) / 60)
	const secs = whole % 60
	if (hours > 0) {
		return `${hours}h ${minutes}m ${secs}s`
	}
	if (minutes > 0) {
		return `${minutes}m ${secs}s`
	}
	return `${secs}s`
}

/**
 * Whole Free route tab view-model. `show` is false only when the board has
 * no usable freetier block at all; every sub-panel then stays hidden and the
 * tab shows "Not reported yet".
 *
 * @param {object|null} board raw body, or the {ok, data} wrapper
 * @return {object}
 */
export function freeRoutePanel(board) {
	const src = asObject(board)
	let ft = null
	if (src) {
		if (src.freetier !== undefined) {
			ft = asObject(src.freetier)
		} else {
			const inner = asObject(src.data)
			ft = inner ? asObject(inner.freetier) : null
		}
	}
	if (!ft) {
		return {
			show: false,
			tiers: [],
			visibleTiers: [],
			disabledTiers: [],
			disabledCount: 0,
			hasTiers: false,
			testing: [],
			hasTesting: false,
			cascade: [],
			automerge: [],
			resets: [],
			catalog: null,
			orText: 'OR —',
		}
	}
	const tiers = tierRows(ft)
	const testing = testingRows(ft)
	return {
		show: true,
		tiers,
		visibleTiers: tiers.filter((tier) => tier.enabled),
		disabledTiers: tiers.filter((tier) => !tier.enabled),
		disabledCount: tiers.filter((tier) => !tier.enabled).length,
		hasTiers: tiers.length > 0,
		testing,
		hasTesting: testing.length > 0,
		cascade: cascadeRows(ft),
		automerge: automergeRows(ft),
		resets: resetRows(ft),
		catalog: catalogSummary(ft),
		orText: orQuotaText(ft),
	}
}
