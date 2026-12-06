/**
 * Board payloads for the Free route tab tests (WP-U5).
 *
 * One shared fixture family feeds every mount test. Shapes follow the r3
 * freetier blocks in docs/plans/work-page-redesign.md section 4.1 as the UI
 * reads them (the collector and sidecar own the same names). Ids are plain
 * lowercase tokens that survive the sidecar secret mask (WT-10).
 */

const LANE_PROVIDERS = ['google', 'qwen', 'zai', 'mistral', 'nvidia', 'xai', 'deepseek', 'meta', 'cohere', 'liquid']

/**
 * A 79-lane freetier fixture: 20 enabled lanes (19 ranked + 1 in timeout),
 * 59 disabled lanes, plus testing, timeouts, resets, cascade, automerge,
 * catalog and OR quota blocks.
 *
 * @param {object} [overrides] deep-merged over the freetier block
 * @return {object} a schema-1 board with a full freetier block
 */
export function board79(overrides = {}) {
	const tiers = []
	for (let i = 0; i < 79; i++) {
		const enabled = i < 20
		const rank = i + 1
		tiers.push({
			lane: `lane-${String(i + 1).padStart(2, '0')}`,
			model: `${LANE_PROVIDERS[i % LANE_PROVIDERS.length]}-m${Math.floor(i / LANE_PROVIDERS.length) + 1}`,
			provider: LANE_PROVIDERS[i % LANE_PROVIDERS.length],
			rank,
			rate: enabled ? 0.9 - i * 0.01 : 0,
			jobs: 10,
			passes: enabled ? 9 - (i % 3) : 0,
			enabled,
			status: enabled ? (i === 3 ? 'cooldown' : 'idle') : 'disabled',
			...(i === 3 ? { timeout_until: '2026-12-03T20:50:00-08:00' } : {}),
		})
	}
	return withFreetier({
		lanes: [],
		tiers,
		testing: testingFixture(),
		timeouts: [{ lane: 'lane-04', until: '2026-12-03T20:50:00-08:00', probe_pending: true, consec_fail: 2, timeouts_in_7d: 1 }],
		resets: resetsFixture(),
		cascade: cascadeFixture(),
		automerge: automergeFixture(),
		catalog: { age_s: 45, new: ['a', 'b'], dead: ['gone'], disabled: ['off-1'], proposed: ['p1', 'p2', 'p3'] },
		or_remaining: 750,
		or_limit: 1000,
	}, overrides)
}

/**
 * Board wrapper with a freetier block merged over the default.
 *
 * @param {object} freetier freetier block contents
 * @param {object} [overrides] deep-merged over the freetier block
 * @param {object} [extra] extra top-level board fields
 * @return {object}
 */
export function withFreetier(freetier, overrides = {}, extra = {}) {
	return {
		schema: 1,
		generated_at: new Date().toISOString(),
		collector: 'workboard',
		freetier: deepMerge(freetier, overrides),
		...extra,
	}
}

/**
 * Per-model testing rows for the r3 progress panel.
 *
 * @return {Array<object>}
 */
export function testingFixture() {
	return [
		{
			lane: 'lane-21',
			model: 'kimi-k2',
			state: 'testing',
			jobs_done: 8,
			jobs_target: 10,
			passes: 7,
			fails: 1,
			distance: { to_ranked: 2, to_timeout: 1, to_disabled: 1 },
		},
		{
			lane: 'lane-22',
			model: 'gemini-flash-x',
			state: 'timeout',
			jobs_done: 4,
			jobs_target: 10,
			passes: 2,
			fails: 2,
			distance: { to_ranked: 6, to_timeout: null, to_disabled: 1 },
			probe_pending: true,
			probe_job: 'probe-9',
			timeout_until: '2026-12-03T20:50:00-08:00',
		},
		{
			lane: 'lane-23',
			model: 'qwen3-coder',
			state: 'probation',
			jobs_done: 2,
			jobs_target: 10,
			passes: 1,
			fails: 1,
			distance: { to_ranked: 8, to_timeout: 1, to_disabled: 2 },
		},
	]
}

/**
 * Reset strip rows: one server `until` row and one legacy cooldown row.
 *
 * @return {Array<object>}
 */
export function resetsFixture() {
	return [
		{ provider: 'google', kind: '5h', until: '2026-12-03T20:50:00-08:00', source: 'usage-probe' },
		{ id: 'grok', remaining_s: 42 },
	]
}

/**
 * Cascade decision rows, newest last.
 *
 * @return {Array<object>}
 */
export function cascadeFixture() {
	return [
		{ t: '2026-12-03T19:02:00-08:00', event: 'handoff', action: 'handoff', lane: 'lane-02', job: 'wb-301', reason: 'rate limit' },
		{ t: '2026-12-03T19:12:00-08:00', event: 'wait', action: 'wait', lane: 'lane-04', job: 'wb-302', reason: 'cooldown', waited: true },
		{ t: '2026-12-03T19:20:00-08:00', event: 'automerge', action: 'automerge', lane: 'lane-01', job: 'wb-299', reason: 'gate PASS' },
	]
}

/**
 * Local auto-merge feed rows.
 *
 * @return {Array<object>}
 */
export function automergeFixture() {
	return [
		{ id: 'wb-299', result: 'merged', at: '2026-12-03T19:20:00-08:00' },
		{ id: 'wb-288', result: 'merged', at: '2026-12-03T18:40:00-08:00' },
	]
}

/**
 * Minimal deep merge: plain objects merge, arrays and scalars replace.
 *
 * @param {object} base
 * @param {object} patch
 * @return {object}
 */
export function deepMerge(base, patch) {
	const out = { ...base }
	for (const key of Object.keys(patch || {})) {
		const value = patch[key]
		if (value && typeof value === 'object' && !Array.isArray(value)
			&& out[key] && typeof out[key] === 'object' && !Array.isArray(out[key])) {
			out[key] = deepMerge(out[key], value)
		} else {
			out[key] = value
		}
	}
	return out
}
