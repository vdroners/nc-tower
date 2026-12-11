/**
 * Ready-to-merge held batches (ALF-28 T2). Reads sanitized `board.held_batches`
 * from the collector hook (output shape of `tools/workboard/holds.group_holds`);
 * never fabricates batches when the object is absent.
 */

const PASS = 'pass'

/**
 * @param {*} value
 * @return {string}
 */
function cleanText(value) {
	return typeof value === 'string' ? value.trim() : ''
}

/**
 * @param {*} job
 * @return {object|null}
 */
function normalizeJob(job) {
	if (!job || typeof job !== 'object' || Array.isArray(job)) {
		return null
	}
	const id = cleanText(job.id)
	if (!id) {
		return null
	}
	const verdict = cleanText(job.gate_verdict).toLowerCase()
	const pass = verdict === PASS
	return {
		id,
		title: cleanText(job.title),
		branch: cleanText(job.branch),
		repo: cleanText(job.repo),
		gateVerdict: verdict || 'unknown',
		pass,
		gateBy: cleanText(job.gate_by),
	}
}

/**
 * @param {*} batch
 * @return {object|null}
 */
function normalizeBatch(batch) {
	if (!batch || typeof batch !== 'object' || Array.isArray(batch)) {
		return null
	}
	const id = cleanText(batch.id) || cleanText(batch.label)
	if (!id) {
		return null
	}
	const jobs = []
	for (const entry of batch.jobs || []) {
		const row = normalizeJob(entry)
		if (row) {
			jobs.push(row)
		}
	}
	const readyN = Number.isFinite(batch.ready_n) ? Math.max(0, batch.ready_n) : jobs.filter((j) => j.pass).length
	const totalN = Number.isFinite(batch.total_n) ? Math.max(0, batch.total_n) : jobs.length
	const progressText = cleanText(batch.progress_text)
		|| (totalN > 0 ? `${readyN} ready` : '')
	const repos = Array.isArray(batch.repos)
		? batch.repos.map((r) => cleanText(r)).filter(Boolean)
		: []
	return {
		id,
		label: cleanText(batch.label) || id,
		ready: batch.ready === true,
		readyN,
		totalN,
		progressText,
		repos,
		jobs,
	}
}

/**
 * @param {object|null|undefined} board schema-1 work board
 * @return {{ show: boolean, summary: string, asOf: string, batches: Array<object>, ungrouped: Array<object>, defaultOpen: boolean, severity: string }}
 */
export function heldBatchesModel(board) {
	const raw = board && board.held_batches
	if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
		return {
			show: false,
			summary: '',
			asOf: '',
			batches: [],
			ungrouped: [],
			defaultOpen: false,
			severity: 'ok',
		}
	}
	const batches = []
	for (const entry of raw.batches || []) {
		const row = normalizeBatch(entry)
		if (row && (row.jobs.length > 0 || row.progressText)) {
			batches.push(row)
		}
	}
	const ungrouped = []
	for (const entry of raw.ungrouped || []) {
		const row = normalizeJob(entry)
		if (row) {
			ungrouped.push(row)
		}
	}
	const batchCount = batches.length
	const jobCount = batches.reduce((n, b) => n + b.jobs.length, 0) + ungrouped.length
	const readyBatches = batches.filter((b) => b.ready).length
	const notReady = batches.some((b) => !b.ready && b.jobs.length > 0)
	const parts = []
	if (batchCount) {
		parts.push(`${batchCount} batch${batchCount === 1 ? '' : 'es'}`)
	}
	if (jobCount) {
		parts.push(`${jobCount} held`)
	}
	if (readyBatches) {
		parts.push(`${readyBatches} ready to merge`)
	}
	const asOf = cleanText(raw.as_of)
	const show = batchCount > 0 || ungrouped.length > 0
	return {
		show,
		summary: parts.join(' · '),
		asOf,
		batches,
		ungrouped,
		defaultOpen: show && (notReady || ungrouped.length > 0),
		severity: notReady || ungrouped.length > 0 ? 'warn' : (show ? 'ok' : 'idle'),
	}
}