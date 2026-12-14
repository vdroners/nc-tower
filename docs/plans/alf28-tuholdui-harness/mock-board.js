// Mock data only. Held-batch shape mirrors src/__tests__/alf28Holds.spec.js.
import { board as base } from '../../../src/__tests__/workUsageFixtures.js'
export function board() {
	return base({
		held_batches: {
			batches: [
				{ id: 'a08in', label: 'a08in', ready: false, ready_n: 1, total_n: 2, progress_text: '1 of 2 ready',
					repos: ['vdroners/nc-gcs', 'vdroners/nc-tower'],
					jobs: [
						{ id: 'a08in-a', gate_verdict: 'pass', repo: 'vdroners/nc-gcs', branch: 'claw/a08in-a', title: 'First' },
						{ id: 'a08in-b', gate_verdict: 'fix_needed', repo: 'vdroners/nc-tower', branch: 'claw/a08in-b' },
					] },
				{ id: 'wb', label: 'wb', ready: true, ready_n: 1, total_n: 1, progress_text: '1 ready',
					repos: ['vdroners/nc-tower'],
					jobs: [{ id: 'wb-fix7', gate_verdict: 'pass', repo: 'vdroners/nc-tower' }] },
			],
			ungrouped: [{ id: 'solo-hold', gate_verdict: 'pass' }],
			as_of: '2026-12-01T16:00:00-08:00',
		},
	})
}
