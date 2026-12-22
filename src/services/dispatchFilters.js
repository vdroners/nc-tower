/**
 * Dispatch board filters (TFS-17). Pure helpers: chip groups for repo,
 * column and lane, plus a text search on slice id and branch.
 *
 * Rules: groups AND together; values inside one group OR together; an
 * empty group does not filter. State lives in the URL query as
 * `repo`, `col`, `lane` (one param per selected value, so a comma in a
 * value survives) and `q` (text). No limit on selections. Read-only:
 * this only narrows what the board shows.
 */

export const FILTER_GROUPS = Object.freeze([
	{ key: 'repo', param: 'repo', label: 'Repo', field: 'repo' },
	{ key: 'column', param: 'col', label: 'Column', field: 'column' },
	{ key: 'lane', param: 'lane', label: 'Lane', field: 'lane' },
])

const SEARCH_PARAM = 'q'
const MAX_QUERY = 80

/**
 * @return {{repo: string[], column: string[], lane: string[], q: string}}
 */
export function emptyFilters() {
	return { repo: [], column: [], lane: [], q: '' }
}

/**
 * @param {string[]} raw every value of one query param
 * @return {string[]} trimmed, without blanks or repeats
 */
function parseList(raw) {
	return Array.from(new Set(raw.map((value) => value.trim()).filter(Boolean)))
}

/**
 * @param {string} search location.search, with or without the "?"
 * @return {{repo: string[], column: string[], lane: string[], q: string}}
 */
export function parseFilters(search) {
	const params = new URLSearchParams(search || '')
	const filters = emptyFilters()
	for (const group of FILTER_GROUPS) {
		filters[group.key] = parseList(params.getAll(group.param))
	}
	filters.q = (params.get(SEARCH_PARAM) || '').trim().slice(0, MAX_QUERY)
	return filters
}

/**
 * Write filters into a query string. Other params (view, tab) are kept;
 * empty groups are removed so a cleared view has a clean URL.
 *
 * @param {string} search current location.search
 * @param {object} filters
 * @return {string} "?a=b" or ""
 */
export function filtersToSearch(search, filters) {
	const params = new URLSearchParams(search || '')
	const f = filters || emptyFilters()
	for (const group of FILTER_GROUPS) {
		const list = Array.isArray(f[group.key]) ? f[group.key].filter(Boolean) : []
		params.delete(group.param)
		for (const value of list) {
			params.append(group.param, value)
		}
	}
	const q = typeof f.q === 'string' ? f.q.trim() : ''
	if (q) {
		params.set(SEARCH_PARAM, q)
	} else {
		params.delete(SEARCH_PARAM)
	}
	const text = params.toString()
	return text ? `?${text}` : ''
}

/**
 * @param {object} filters
 * @return {boolean}
 */
export function hasFilters(filters) {
	return !!filters && (FILTER_GROUPS.some((g) => (filters[g.key] || []).length > 0) || !!filters.q)
}

/**
 * Add or remove one chip value.
 *
 * @param {object} filters
 * @param {string} key repo | column | lane
 * @param {string} value
 * @return {object} a new filters object
 */
export function toggleChip(filters, key, value) {
	const next = { ...emptyFilters(), ...filters }
	const list = Array.isArray(next[key]) ? next[key].slice() : []
	const at = list.indexOf(value)
	if (at >= 0) {
		list.splice(at, 1)
	} else {
		list.push(value)
	}
	next[key] = list
	return next
}

/**
 * @param {object} card slice card (id, branch, repo, lane, column)
 * @param {object} filters
 * @return {boolean}
 */
export function cardMatches(card, filters) {
	for (const group of FILTER_GROUPS) {
		const wanted = filters[group.key] || []
		if (wanted.length && !wanted.includes(card[group.field])) {
			return false
		}
	}
	const q = (filters.q || '').trim().toLowerCase()
	if (q) {
		const hay = `${card.id}\n${card.branch || ''}`.toLowerCase()
		if (!hay.includes(q)) {
			return false
		}
	}
	return true
}

/**
 * Narrow the board columns. Columns stay (with their order) so the
 * layout does not jump; only cards are removed.
 *
 * @param {Array<{id: string, label: string, cards: object[]}>} columns
 * @param {object} filters
 * @return {Array<object>}
 */
export function filterColumns(columns, filters) {
	if (!hasFilters(filters)) {
		return columns
	}
	return columns.map((column) => ({
		...column,
		cards: column.cards.filter((card) => cardMatches(card, filters)),
	}))
}

/**
 * Chip options per group, from the unfiltered board. Selected values that
 * the board no longer has (e.g. from an old URL) stay visible so they can
 * be cleared. When there are cards but none carries the group's field,
 * the group is `noReading` and its chips have a null count, not 0. When
 * only some cards lack it, `missing` says how many, and every count in the
 * group is a lower bound.
 *
 * @param {Array<object>} columns unfiltered columns
 * @param {object} filters
 * @return {Array<{key: string, label: string, noReading: boolean, missing: number, options: Array<{value: string, label: string, count: number|null, active: boolean}>}>}
 */
export function filterGroups(columns, filters) {
	return FILTER_GROUPS.map((group) => {
		const counts = new Map()
		const labels = new Map()
		let missing = 0
		if (group.key === 'column') {
			for (const column of columns) {
				counts.set(column.id, column.cards.length)
				labels.set(column.id, column.label)
			}
		} else {
			for (const column of columns) {
				for (const card of column.cards) {
					const value = card[group.field]
					if (value) {
						counts.set(value, (counts.get(value) || 0) + 1)
					} else {
						missing++
					}
				}
			}
		}
		const noReading = counts.size === 0 && columns.some((column) => column.cards.length > 0)
		const selected = filters[group.key] || []
		for (const value of selected) {
			if (!counts.has(value)) {
				counts.set(value, 0)
			}
		}
		const options = Array.from(counts.keys()).sort().map((value) => ({
			value,
			label: labels.get(value) || value,
			count: noReading ? null : counts.get(value),
			active: selected.includes(value),
		}))
		if (group.key === 'column') {
			const order = columns.map((c) => c.id)
			options.sort((a, b) => order.indexOf(a.value) - order.indexOf(b.value))
		}
		return { key: group.key, label: group.label, noReading, missing, options }
	})
}
