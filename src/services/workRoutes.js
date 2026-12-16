/**
 * Work header route strip (ALF-28 T4).
 *
 * Reads the route dicts the collector already built (`board.routes`).
 * It does not fetch, does not read the clock, and does not invent a count
 * when a figure is missing. A stale reading keeps its stale mark.
 */

/**
 * @param {unknown} value
 * @return {string}
 */
function textField(value) {
	return typeof value === 'string' ? value.trim() : ''
}

/**
 * @param {string} state
 * @param {boolean} stale
 * @return {string[]}
 */
function marksFor(state, stale) {
	const marks = []
	if (state === 'crit') {
		marks.push('crit')
	} else if (state === 'warn') {
		marks.push('warn')
	}
	if (stale) {
		marks.push('stale')
	}
	return marks
}

/**
 * @param {string} text
 * @param {string} state
 * @param {boolean} stale
 * @return {string}
 */
function withMarks(text, state, stale) {
	const marks = marksFor(state, stale)
	return marks.length ? `${text} [${marks.join('/')}]` : text
}

/**
 * One route's compact words. Same shape as tools/workboard/routes.py
 * `_segment`, except a paused route keeps the board's pause reason so the
 * PT time stays on screen.
 *
 * @param {unknown} route
 * @return {string|null}
 */
export function routeSegment(route) {
	if (!route || typeof route !== 'object' || Array.isArray(route)) {
		return null
	}
	const label = textField(route.label) || textField(route.id) || '?'
	const state = textField(route.state)
	const stale = route.stale === true
	const reason = textField(route.reason)

	if (state === 'paused') {
		if (!reason) {
			return `${label} paused`
		}
		if (reason.toLowerCase().startsWith('paused')) {
			return `${label} ${reason}`
		}
		return `${label} paused: ${reason}`
	}

	const known = state === 'ok' || state === 'warn' || state === 'crit'
	const used = textField(route.used_text)
	const limit = textField(route.limit_text)
	// Unknown, blank, or an explicit "unknown" figure is not a current count.
	if (!known || !used || used === 'unknown') {
		const text = reason ? `${label} unknown: ${reason}` : `${label} unknown`
		const markedState = state === 'crit' || state === 'warn' ? state : ''
		return withMarks(text, markedState, stale)
	}

	let usedSeg = used
	if (route.kind === 'paid' && /^\d+$/.test(used) && /^\d+$/.test(limit)) {
		usedSeg = `${used}/${limit}`
	}
	return withMarks(`${label} ${usedSeg}`, state, stale)
}

/**
 * Cost line for one route. Empty when the board sent no cost.
 * A present cost is always labelled CLI-reported. Never a fabricated $0.
 *
 * @param {unknown} route
 * @return {string}
 */
export function routeCostLabel(route) {
	if (!route || typeof route !== 'object') {
		return ''
	}
	const text = textField(route.cost_text)
	if (!text) {
		return ''
	}
	if (text.toLowerCase().includes('cli-reported')) {
		return text
	}
	return `CLI-reported, ${text}`
}

/**
 * Percent for a fresh ok/warn/crit reading whose used_text is "N%".
 * Stale, paused, unknown, and slot counts return null so the UI does not
 * draw them as a current bar.
 *
 * @param {object} route
 * @param {string} state
 * @param {boolean} stale
 * @return {number|null}
 */
function routePercent(route, state, stale) {
	if (stale || (state !== 'ok' && state !== 'warn' && state !== 'crit')) {
		return null
	}
	const match = /^(\d+(?:\.\d+)?)%$/.exec(textField(route.used_text))
	if (!match) {
		return null
	}
	const number = Number(match[1])
	return Number.isFinite(number) ? number : null
}

/**
 * UsageBar thresholds that follow the route state instead of re-scoring it.
 *
 * @param {string} state
 * @return {{warn: number, crit: number}}
 */
function barThresholds(state) {
	if (state === 'crit') {
		return { warn: 0, crit: 0 }
	}
	if (state === 'warn') {
		return { warn: 0, crit: 101 }
	}
	return { warn: 101, crit: 101 }
}

/**
 * @param {Array<object>|null|undefined} routes
 * @return {string}
 */
export function routeStripText(routes) {
	if (!Array.isArray(routes)) {
		return ''
	}
	return routes
		.map((entry) => routeSegment(entry))
		.filter((line) => typeof line === 'string' && line.length > 0)
		.join(' · ')
}

/**
 * View model for the Work header strip.
 *
 * @param {Array<object>|null|undefined} routes `board.routes`, or null when absent
 * @return {{ show: boolean, segments: Array<object>, phoneLine: string }}
 */
export function routeStripModel(routes) {
	const hidden = { show: false, segments: [], phoneLine: '' }
	if (!Array.isArray(routes) || routes.length === 0) {
		return hidden
	}
	const segments = []
	for (const entry of routes) {
		const text = routeSegment(entry)
		if (!text || !entry || typeof entry !== 'object') {
			continue
		}
		const state = textField(entry.state) || 'unknown'
		const stale = entry.stale === true
		const cost = routeCostLabel(entry)
		const titleParts = []
		const reason = textField(entry.reason)
		const asOf = textField(entry.as_of_text)
		if (reason) {
			titleParts.push(reason)
		}
		if (cost) {
			titleParts.push(cost)
		}
		if (asOf) {
			titleParts.push(asOf)
		}
		const thresholds = barThresholds(state)
		segments.push({
			id: textField(entry.id) || textField(entry.label) || 'route',
			text,
			state,
			stale,
			cost,
			title: titleParts.length ? titleParts.join(' · ') : null,
			percent: routePercent(entry, state, stale),
			warn: thresholds.warn,
			crit: thresholds.crit,
		})
	}
	if (!segments.length) {
		return hidden
	}
	let phoneLine = segments.map((item) => item.text).join(' · ')
	if (segments.some((item) => item.cost)) {
		phoneLine += ' · costs CLI-reported'
	}
	return { show: true, segments, phoneLine }
}

export default {
	routeSegment,
	routeCostLabel,
	routeStripText,
	routeStripModel,
}
