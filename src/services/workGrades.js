/**
 * Lane grades (ALF-28 TFS-12). Read-only view of the board's `grades`
 * block, built by the collector (tools/workboard/grades.py). The board is
 * the source of truth: nothing here recomputes a grade, a success rate, or
 * a verdict. Absent block means "not reported yet", never an empty list
 * dressed up as zeroes.
 */

const GRADE_CLASS = {
	A: 'nc-tower-chip',
	B: 'nc-tower-chip',
	C: 'nc-tower-chip',
	D: 'nc-tower-chip nc-tower-chip--warn',
	F: 'nc-tower-chip nc-tower-chip--warn',
	U: 'nc-tower-chip nc-tower-chip--warn',
}

/**
 * @param {*} value
 * @return {string}
 */
function cleanText(value) {
	return typeof value === 'string' ? value.trim() : ''
}

/**
 * @param {*} value
 * @return {number|null}
 */
function cleanCount(value) {
	if (typeof value === 'boolean' || value == null) {
		return null
	}
	const n = typeof value === 'number' ? value : Number(value)
	if (!Number.isFinite(n) || n < 0) {
		return null
	}
	return Math.round(n)
}

/**
 * @param {*} value
 * @return {boolean|null}
 */
function cleanFlag(value) {
	if (typeof value === 'boolean') {
		return value
	}
	return null
}

/**
 * Normalise one grade row. Returns null when the row carries no lane id.
 *
 * @param {*} row
 * @return {object|null}
 */
function normalizeGrade(row) {
	if (!row || typeof row !== 'object' || Array.isArray(row)) {
		return null
	}
	const id = cleanText(row.id)
	if (!id) {
		return null
	}
	const grade = cleanText(row.grade).toUpperCase()
	const attempts = cleanCount(row.attempts)
	const built = cleanCount(row.built)
	const probation = cleanFlag(row.probation) === true
	const disabled = cleanFlag(row.disabled) === true
	const successText = cleanText(row.success_text)
	// The board's success_text is the source of truth for counts. Only fall
	// back to attempts/built when it is absent, and never invent a count:
	// a missing or "unknown" reading says "no reading", not "0/0" or "N/N".
	let countsText = ''
	if (!successText) {
		countsText = attempts != null && built != null ? `${built}/${attempts} built` : 'no reading'
	} else if (/^unknown\b/i.test(successText)) {
		countsText = 'no reading'
	}
	return {
		id,
		countsText,
		model: cleanText(row.model),
		provider: cleanText(row.provider),
		grade,
		gradeClass: GRADE_CLASS[grade.replace(/[+-]$/, '')] || 'nc-tower-chip',
		successText,
		verdictText: cleanText(row.verdict_text),
		lastError: cleanText(row.last_error),
		disabledReason: cleanText(row.disabled_reason),
		probation,
		disabled,
		attempts,
		built,
	}
}

/**
 * @param {object|null|undefined} board schema-1 work board
 * @return {{show: boolean, reported: boolean, summary: string, rows: Array<object>, defaultOpen: boolean, severity: string}}
 */
export function gradesModel(board) {
	const raw = board && board.grades
	if (!Array.isArray(raw)) {
		return {
			show: true,
			reported: false,
			summary: 'Not reported yet',
			rows: [],
			emptyText: 'Not reported yet',
			defaultOpen: false,
			severity: 'idle',
		}
	}
	const rows = []
	for (const entry of raw) {
		const row = normalizeGrade(entry)
		if (row) {
			rows.push(row)
		}
	}
	const attention = rows.some((row) => row.disabled || row.probation || row.grade.startsWith('F') || row.grade.startsWith('D'))
	const summary = rows.length === 0
		? 'Not reported yet'
		: `${rows.length} lane${rows.length === 1 ? '' : 's'} · ${rows.filter((row) => row.probation).length} on probation · ${rows.filter((row) => row.disabled).length} disabled`
	return {
		show: true,
		reported: rows.length > 0,
		summary,
		rows,
		emptyText: 'Not reported yet',
		defaultOpen: false,
		severity: attention ? 'warn' : (rows.length ? 'ok' : 'idle'),
	}
}
