import { digestAge } from './workboard.js'

const FREE_HOT = new Set(['building', 'reviewing', 'disabled', 'dead'])
const FREE_WARN = new Set(['disabled', 'dead', 'cooldown', 'day-capped'])

/**
 * Finite quota or duration. A boolean is not a number.
 *
 * @param {*} value
 * @return {number|null}
 */
function finiteNumber(value) {
	if (typeof value === 'boolean' || value == null || value === '') {
		return null
	}
	const n = typeof value === 'number' ? value : Number(value)
	return Number.isFinite(n) ? n : null
}

/**
 * @param {...*} values
 * @return {string}
 */
function firstText(...values) {
	for (const value of values) {
		if (typeof value === 'string' && value.trim()) {
			return value.trim()
		}
	}
	return ''
}

/**
 * ftq treats a missing enabled key as on. An explicit false or null is off.
 *
 * @param {object} lane
 * @return {boolean}
 */
function laneIsEnabled(lane) {
	if (!Object.prototype.hasOwnProperty.call(lane, 'enabled')) {
		return true
	}
	return lane.enabled === true
}

/**
 * @param {*} status
 * @return {string}
 */
function laneStatus(status) {
	return typeof status === 'string' ? status.trim().toLowerCase() : ''
}

/**
 * Short model name. Drops a leading "<provider>/" prefix when the lane names one.
 *
 * @param {*} model
 * @param {*} provider
 * @return {string}
 */
function shortModel(model, provider) {
	if (typeof model !== 'string') {
		return ''
	}
	let text = model.trim()
	const prov = typeof provider === 'string' ? provider.trim() : ''
	if (prov && text.toLowerCase().startsWith(`${prov.toLowerCase()}/`)) {
		text = text.slice(prov.length + 1)
	}
	return text
}

/**
 * @param {number} seconds
 * @return {string}
 */
function formatSpan(seconds) {
	const s = Math.max(0, Math.round(seconds))
	if (s >= 86400) {
		const days = Math.floor(s / 86400)
		const hours = Math.round((s % 86400) / 3600)
		return hours > 0 ? `${days}d ${hours}h` : `${days}d`
	}
	if (s >= 3600) {
		const hours = Math.floor(s / 3600)
		const minutes = Math.round((s % 3600) / 60)
		return minutes > 0 ? `${hours}h ${minutes}m` : `${hours}h`
	}
	if (s >= 60) {
		return `${Math.round(s / 60)}m`
	}
	return `${s}s`
}

/**
 * @param {*} value
 * @return {number}
 */
function listCount(value) {
	if (Array.isArray(value)) {
		return value.length
	}
	const n = finiteNumber(value)
	if (n == null || n < 0) {
		return 0
	}
	return Math.round(n)
}

/**
 * Today's counts. A lane with only zeros stays quiet.
 *
 * @param {object} lane
 * @return {string}
 */
function countLine(lane) {
	const specs = [
		['built', 'built'],
		['failed', 'failed'],
		['gate_pass', 'gate pass'],
		['gate_fix', 'fix'],
	]
	const parts = []
	let any = false
	for (const [key, label] of specs) {
		if (!Object.prototype.hasOwnProperty.call(lane, key)) {
			continue
		}
		const n = finiteNumber(lane[key])
		if (n == null || n < 0) {
			continue
		}
		const shown = Math.round(n)
		if (shown > 0) {
			any = true
		}
		parts.push(`${shown} ${label}`)
	}
	return any ? parts.join(' · ') : ''
}

/**
 * @param {*} value
 * @return {Array<{id: string, state: string}>}
 */
function pairList(value) {
	if (!Array.isArray(value)) {
		return []
	}
	const out = []
	for (const row of value) {
		if (!row || typeof row !== 'object' || Array.isArray(row)) {
			continue
		}
		const id = typeof row.id === 'string' ? row.id.trim() : ''
		const state = typeof row.state === 'string' ? row.state.trim() : ''
		if (!id && !state) {
			continue
		}
		out.push({ id, state })
	}
	return out
}

/**
 * Cooldowns whose remaining_s is greater than 0. Names render as "nvidia 4m".
 *
 * @param {*} list
 * @return {string}
 */
function cooldownText(list) {
	if (!Array.isArray(list)) {
		return ''
	}
	const names = []
	let count = 0
	for (const row of list) {
		if (!row || typeof row !== 'object' || Array.isArray(row)) {
			continue
		}
		const remaining = finiteNumber(row.remaining_s)
		if (remaining == null || remaining <= 0) {
			continue
		}
		count += 1
		const name = firstText(row.id, row.provider, row.name)
		if (name) {
			names.push(`${name} ${formatSpan(remaining)}`)
		}
	}
	if (!count) {
		return ''
	}
	const head = count === 1 ? '1 cooldown' : `${count} cooldowns`
	return names.length ? `${head} · ${names.join(' · ')}` : head
}

/**
 * @param {*} digest
 * @return {string}
 */
function digestLine(digest) {
	if (typeof digest === 'string') {
		return digest.trim()
	}
	if (!digest || typeof digest !== 'object' || Array.isArray(digest)) {
		return ''
	}
	const line = typeof digest.line === 'string' ? digest.line.trim() : ''
	const at = typeof digest.at === 'string' ? digest.at.trim() : ''
	if (line && at) {
		return `${line} · ${at}`
	}
	return line || at
}

/**
 * @param {*} catalog
 * @return {object|null}
 */
function catalogView(catalog) {
	if (!catalog || typeof catalog !== 'object' || Array.isArray(catalog)) {
		return null
	}
	const age = finiteNumber(catalog.age_s)
	return {
		newCount: listCount(catalog.new),
		deadCount: listCount(catalog.dead),
		disabledCount: listCount(catalog.disabled),
		proposedCount: listCount(catalog.proposed),
		age: age == null ? '' : formatSpan(Math.max(0, age)),
	}
}

/**
 * Read-only free-tier panel. The busy/total/OR line is the FT4 header chip.
 * A missing freetier object hides the section. No start or stop controls.
 *
 * @param {object|null} board
 * @param {object} [header] headerInfo() result
 * @return {object}
 */
export function buildFreePanel(board, header, nowMs) {
	const empty = {
		show: false,
		freeLine: '',
		orText: '',
		summary: '',
		cooldownLabel: '',
		lanes: [],
		catalog: null,
		escalations: [],
		holds: [],
		digest: '',
		severity: 'ok',
		defaultOpen: true,
	}
	const ft = board && board.freetier
	if (!ft || typeof ft !== 'object' || Array.isArray(ft)) {
		return empty
	}
	const orRemaining = finiteNumber(ft.or_remaining)
	const orLimit = finiteNumber(ft.or_limit)
	const fallbackOr = orRemaining == null || orLimit == null
		? 'OR —'
		: `OR ${orRemaining}/${orLimit}`

	let laneBusy = 0
	let laneTotal = 0
	let hotLane = false
	const lanes = []
	const rawLanes = Array.isArray(ft.lanes) ? ft.lanes : []
	rawLanes.forEach((lane, index) => {
		if (!lane || typeof lane !== 'object' || Array.isArray(lane)) {
			return
		}
		const status = laneStatus(lane.status)
		if (laneIsEnabled(lane)) {
			laneTotal += 1
		}
		if (status === 'building' || status === 'reviewing') {
			laneBusy += 1
		}
		if (FREE_HOT.has(status)) {
			hotLane = true
		}
		const id = firstText(lane.id, lane.lane)
		if (!id) {
			return
		}
		const trial = lane.trial === true
		lanes.push({
			key: `${id}-${index}`,
			id,
			model: shortModel(lane.model, lane.provider),
			badge: trial ? 'trial' : 'promoted',
			status,
			statusClass: FREE_WARN.has(status) ? 'nc-tower-chip--warn' : '',
			job: typeof lane.job === 'string' ? lane.job.trim() : '',
			counts: countLine(lane),
		})
	})

	const headerLine = header && typeof header.freeLine === 'string' ? header.freeLine : ''
	const headerOr = header && typeof header.orText === 'string' ? header.orText : ''
	const freeLine = Array.isArray(ft.lanes)
		? headerLine || `Free ${laneBusy}/${laneTotal} busy · ${fallbackOr}`
		: `Free lanes unknown · ${fallbackOr}`
	const orText = headerOr || fallbackOr
	const cooling = cooldownText(ft.cooldowns)
	const alive = ft.daemon && (ft.daemon.alive ?? ft.daemon.pid_alive)
	const daemonText = alive === true
		? (header.stale ? 'Daemon alive (stale)' : 'Daemon alive')
		: (alive === false ? (header.stale ? 'Daemon dead (stale)' : 'Daemon dead') : 'Daemon unknown')
	const age = digestAge(ft.digest && ft.digest.at, nowMs)
	const digestAgeText = age == null ? 'Digest age unknown' : `Digest age ${Math.floor(age / 60)} min`
	const paused = ft.paused === true ? 'Paused' : ''
	const summary = [freeLine, cooling, daemonText, digestAgeText, paused].filter(Boolean).join(' · ')
	const catalog = catalogView(ft.catalog)
	const escalations = pairList(ft.escalations)
	const holds = pairList(ft.holds)
	const catalogHot = catalog != null && (catalog.deadCount > 0 || catalog.disabledCount > 0)
	const attention = hotLane || catalogHot || escalations.length > 0 || holds.length > 0
	const warn = lanes.some((lane) => lane.status === 'disabled' || lane.status === 'dead')
		|| catalogHot
		|| escalations.length > 0
		|| holds.length > 0

	return {
		show: true,
		freeLine,
		orText,
		summary,
		cooldownLabel: cooling,
		lanes,
		catalog,
		escalations,
		holds,
		digest: digestLine(ft.digest),
		severity: alive === false ? 'crit' : (warn || paused ? 'warn' : (alive == null || header.stale ? 'idle' : 'ok')),
		// Building, reviewing, disabled, or dead lanes, plus escalations and holds, start open.
		defaultOpen: attention || alive === false,
	}
}

export const VIEW_KEY = 'nc-tower-work-view-v1'
export const VIEWS = ['simple', 'detail']
export const DEFAULT_VIEW = 'simple'
/** Seconds after which "Updated N s ago" turns amber, then red (three missed collector runs). */
export const STALE_AMBER_S = 90
export const STALE_RED_S = 180

/**
 * @param {*} value
 * @return {string}
 */
function cleanTab(value) {
	return typeof value === 'string' && /^[a-z][a-z0-9-]{0,23}$/.test(value) ? value : ''
}

/**
 * Resolve the view and tab. The URL wins, then the stored choice, then Simple.
 * Any other query key (including a legacy `ui`) is ignored: there is one mode.
 *
 * @param {string} search location.search
 * @param {string|null} stored the localStorage value
 * @return {{view: string, tab: string}}
 */
export function parseViewState(search, stored) {
	let params
	try {
		params = new URLSearchParams(search || '')
	} catch (error) {
		params = new URLSearchParams('')
	}
	const fromUrl = params.get('view')
	const view = VIEWS.includes(fromUrl) ? fromUrl : (VIEWS.includes(stored) ? stored : DEFAULT_VIEW)
	return { view, tab: view === 'detail' ? cleanTab(params.get('tab')) : '' }
}

/**
 * Rewrite only the view and tab keys; keep every other query key.
 *
 * @param {string} search current location.search
 * @param {{view: string, tab: string}} state
 * @return {string} query string including the leading "?", or ""
 */
export function viewSearch(search, state) {
	const params = new URLSearchParams(search || '')
	params.set('view', VIEWS.includes(state.view) ? state.view : DEFAULT_VIEW)
	const tab = state.view === 'detail' ? cleanTab(state.tab) : ''
	if (tab) {
		params.set('tab', tab)
	} else {
		params.delete('tab')
	}
	const text = params.toString()
	return text ? `?${text}` : ''
}

/**
 * @param {number|null} updatedMs when the data was generated
 * @param {number} nowMs
 * @return {{text: string, level: string, ageS: number|null}}
 */
export function updatedInfo(updatedMs, nowMs) {
	if (updatedMs == null || !Number.isFinite(updatedMs)) {
		return { text: 'Updated —', level: 'unknown', ageS: null }
	}
	const ageS = Math.max(0, Math.floor((nowMs - updatedMs) / 1000))
	const level = ageS > STALE_RED_S ? 'crit' : (ageS > STALE_AMBER_S ? 'warn' : 'ok')
	let text
	if (ageS < 60) {
		text = `Updated ${ageS} s ago`
	} else if (ageS < 3600) {
		text = `Updated ${Math.floor(ageS / 60)} min ago`
	} else {
		text = `Updated ${Math.floor(ageS / 3600)} h ago`
	}
	return { text, level, ageS }
}
