/**
 * Board payloads for the Work tab usage panel tests, one helper per fixture:
 * the full roll-up, a partial token total, the health strip, and a board with
 * no usage data. Field names follow the sidecar allowlist in
 * sidecar/workboard.py.
 */

/**
 * @param {object} [extra] board fields that override the fixture
 * @return {object} a schema-1 work board
 */
export function board(extra = {}) {
	return {
		schema: 1,
		generated_at: new Date().toISOString(),
		collector: 'workboard',
		slots: { used: 1, max: 3 },
		providers: [
			{
				id: 'zai',
				runs: 12,
				ok: 9,
				rate_limits: 3,
				timeouts: 1,
				last_success: '2026-11-30T13:40:00-08:00',
				backoff_s: 30,
				empty_replies: 2,
			},
			{
				id: 'gemini',
				runs: 8,
				ok: 8,
				last_success: '2026-11-30T13:55:00-08:00',
			},
			{
				id: 'nvidia',
				runs: 5,
				ok: 1,
			},
			{
				id: 'openrouter',
				runs: 3,
				ok: 3,
				rate_limits: 1,
			},
		],
		ledger: {
			today_usd: 1.85,
			week_usd: 9.4,
			saved_usd: 4.5,
			saved_basis: 'free-tier tokens over the last 24 h',
			partial: false,
		},
		items: [
			{
				id: 'wb-c1-view',
				title: 'C1 read-only Work tab',
				stage: 'building',
				cost_usd: 0.9,
				cost_kind: 'estimate',
				to_merge_usd: 0.6,
				usd_per_verified_item: 0.2,
				builds: 2,
				gates: 1,
				reruns: 1,
				merge_tests: 1,
			},
			{
				id: 'wb-c2-usage',
				title: 'C2 usage panel',
				stage: 'queued',
				to_merge_usd: null,
				usd_per_verified_item: 0.15,
			},
		],
		...extra,
	}
}