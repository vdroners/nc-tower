import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import App from '../App.vue'
import { fetchBoard } from '../services/workboard.js'
import Work from '../views/Work.vue'

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return {
		...actual,
		fetchBoard: vi.fn(),
	}
})

const mounted = []

/**
 * @param {number} px
 */
function setWidth(px) {
	Object.defineProperty(window, 'innerWidth', {
		configurable: true,
		writable: true,
		value: px,
	})
}

/**
 * @param {object} [extra]
 * @return {object}
 */
function board(extra = {}) {
	return {
		schema: 1,
		generated_at: new Date().toISOString(),
		slots: { used: 2, max: 3 },
		claude: {
			five_hour: 0.20,
			seven_day: 0.92,
			resets: { seven_day: '2026-12-03T04:00:00-08:00' },
			age_s: 12,
		},
		queues: [{ id: 'fu-queue', paused: false, current: 'w5-fu-4-relabel-docs', remaining: 12 }],
		needs_sarge: [{
			id: 'q1',
			type: 'ask',
			question: 'Rerun FU-1 or hold?',
			options: ['hold', 'rerun'],
			rec: 'rerun',
			asked_at: '1:20 PM PT',
		}],
		items: [
			{
				id: 'doubled-name',
				title: 'Fix the doubled name on card 166',
				stage: 'failed',
				builder_label: 'OpenClaw',
				model: 'glm-4.7-flash',
				branch: 'fix/doubled-name',
				percent: 40,
				percent_kind: 'est',
				claimed_unverified: 2,
				now: 'Waiting on the provider',
				elapsed_s: 600,
				verdict: 'failed: rate limits, no commits',
				attempts: [{ kind: 'build', n: 1, status: 'failed', ended_at: '2026-11-30T10:00:00-08:00' }],
				checklist: [
					{ label: 'F1 shared helper', state: 'verified', commit: '2e28ceb6a' },
					{ label: 'F2 bad hash', state: 'verified', commit: 'NOPE' },
					{ label: 'F3 pending row', state: 'pending' },
					{ label: 'F4 dropped row', state: 'dropped' },
					{ label: 'F5 claimed row', state: 'claimed', commit: 'not-a-hash' },
				],
			},
			{
				id: 'signed-amend',
				title: 'Let a signed preflight be amended',
				stage: 'building',
				builder_label: 'SuperGrok',
				model: 'grok-4.7',
				branch: 'fix/amend',
				percent: 33,
				percent_kind: 'verified',
				claimed_unverified: 1,
				now: 'Editing the checklist',
				elapsed_s: 1620,
			},
			{
				id: 'ncsim',
				title: 'NC Sim multi-vehicle infra',
				stage: 'building',
				builder_label: 'SuperGrok',
				model: 'grok-4.7',
				branch: 'feat/ncsim',
				percent: 50,
				percent_kind: 'est',
				claimed_unverified: 0,
				now: 'Running tests',
				elapsed_s: 120,
			},
			...[1, 2, 3, 4, 5, 6].map((n) => ({
				id: `q${n}`,
				title: `Queue row ${n}`,
				stage: 'queued',
				queue: String(n),
				builder_label: 'OpenClaw',
				model: 'glm-4.7-flash',
				percent: 0,
				percent_kind: 'est',
			})),
			{
				id: 'shipped',
				title: 'Shipped the scrubber',
				stage: 'merged',
				builder_label: 'SuperGrok',
				model: 'grok-4.7',
				ended_at: new Date().toISOString(),
				percent: 95,
				percent_kind: 'verified',
			},
		],
		...extra,
	}
}

/**
 * @param {object} root component
 * @return {object|null}
 */
function findNamed(root, name) {
	if (root.$options && root.$options.name === name) {
		return root
	}
	for (const child of root.$children || []) {
		const found = findNamed(child, name)
		if (found) {
			return found
		}
	}
	return null
}

/**
 * @param {object} component
 * @param {object} [props]
 * @return {Promise<object>}
 */
async function mount(component, props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(component, { props }),
	}).$mount(el)
	mounted.push(vm)
	await vi.waitFor(() => {
		const work = findNamed(vm, 'Work')
		if (!work || work.loading) {
			throw new Error('still loading')
		}
	})
	return vm
}

/**
 * @param {Element} root
 * @return {string[]}
 */
function sectionTitles(root) {
	return [...root.querySelectorAll('.nc-tower-section__title')].map((el) => el.textContent.trim())
}

describe('Work view', () => {
	beforeEach(() => {
		localStorage.clear()
		setWidth(1200)
		fetchBoard.mockReset()
		fetchBoard.mockResolvedValue(board())
	})

	afterEach(() => {
		vi.restoreAllMocks()
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) {
				vm.$el.remove()
			}
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('renders the sections in order and the header from the view-model', async () => {
		const vm = await mount(Work)
		expect(sectionTitles(vm.$el)).toEqual([
			'Lane grades',
			'Needs Sarge',
			'Problems',
			'Active',
			'Queued',
			'Done today',
		])
		expect(vm.$el.textContent).toContain('Slots 2/3')
		expect(vm.$el.textContent).toContain('resets Thu 4:00 AM PT')
		// r2 ruling: the Work page ignores the retired FU queues[] chip.
		expect(vm.$el.textContent).not.toContain('FU queue: 12 left · running w5-fu-4-relabel-docs')
		expect(vm.$el.textContent).toContain('Next up')
		expect(vm.$el.textContent).toContain('Not reported yet')
		expect(vm.$el.querySelector('.nc-tower-work-level--amber')).toBeTruthy()
		expect(vm.$el.textContent).toContain('20%')
		expect(vm.$el.textContent).toContain('92%')

		const ask = vm.$el.querySelector('.nc-tower-work-ask__options li')
		expect(ask.textContent).toContain('Rec:')
		expect(ask.textContent).toContain('rerun')

		const done = [...vm.$el.querySelectorAll('.nc-tower-section')].find((el) => {
			return el.querySelector('.nc-tower-section__title').textContent.trim() === 'Done today'
		})
		expect(done.classList.contains('nc-tower-section--open')).toBe(false)

		const work = findNamed(vm, 'Work')
		expect(work.poller.tasks.get('work-summary').intervalMs).toBe(30000)
		const stop = vi.spyOn(work.poller, 'stop')
		vm.$destroy()
		expect(stop).toHaveBeenCalled()
	})

	it('renders the Claude usage age next to the meters and omits it when missing', async () => {
		const vm = await mount(Work)
		const header = vm.$el.querySelector('.nc-tower-work-header:not(.nc-tower-work-header--compact)')
		const age = header.querySelector('.nc-tower-work-usage-age')
		expect(age).toBeTruthy()
		expect(age.textContent.trim()).toBe('0 min')
		expect(header.querySelector('.nc-tower-work-meter')).toBeTruthy()
		expect(age.compareDocumentPosition(header.querySelector('.nc-tower-work-reset')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

		fetchBoard.mockResolvedValue(board({
			claude: {
				five_hour: 0.20,
				seven_day: 0.92,
				resets: { seven_day: '2026-12-03T04:00:00-08:00' },
			},
		}))
		const missing = await mount(Work)
		expect(missing.$el.querySelector('.nc-tower-work-usage-age')).toBeNull()
		expect(missing.$el.textContent).toContain('resets Thu 4:00 AM PT')

		fetchBoard.mockResolvedValue(board({
			claude: {
				five_hour: 0.20,
				seven_day: 0.92,
				resets: { seven_day: '2026-12-03T04:00:00-08:00' },
				age_s: 1800,
			},
		}))
		const stamped = await mount(Work)
		expect(stamped.$el.querySelector('.nc-tower-work-usage-age').textContent.trim()).toBe('30 min')
	})

	it('renders the schema 1 additions at phone width alongside operator asks', async () => {
		setWidth(375)
		fetchBoard.mockResolvedValue({ ok: true, data: board({
			claude: { profiles: {
				p1: { five_hour: 0, seven_day: 0.95, age_s: 12, stale: false,
					resets: { five_hour: '2026-12-03T03:00:00Z', seven_day: '2026-12-03T12:00:00Z' } },
				p2: { five_hour: 0.2, seven_day: 0.35, age_s: 1900, stale: true, resets: {} },
			} },
			slots: { used: 3, max: 4, builders_used: 1, builders_max: 3, reviews: 1, merge_tests: 1, free_lanes_running: 0 },
			pools: [
				{ id: 'cursor-pool', pct: 64, stale: false, resets: '2026-12-03T12:00:00Z' },
				{ id: 'composer-trial', count: 0, limit: 5 },
				{ id: 'grok-paid-wait', reason: 'Usage balance exhausted', since: '2026-12-02T18:00:00-08:00' },
			],
			ledger: { today_usd: 0, week_usd: 12.43, saved_usd: null, partial: true },
			providers: [
				{ id: 'claude-p1', runs: 2, ok: 2, state: 'amber', blocked_reason: 'On hold', reset_at: '2026-12-03T12:00:00Z' },
				{ id: 'claude-p2', runs: 2, ok: 2, state: 'stale' },
				{ id: 'grok', runs: 3, ok: 3, state: 'amber', blocked_reason: 'Usage balance exhausted' },
				{ id: 'codex', runs: 1, ok: 1, state: 'green' },
				{ id: 'cursor', runs: null, ok: null, state: 'unknown' },
			],
			needs_sarge: [
				{ id: 'daemon-dead', severity: 'error', text: 'The free-tier queue daemon is down.', since: '2026-12-02T18:00:00-08:00' },
				{ id: 'ask', type: 'ask', question: 'Hold the next build?' },
			],
			items: [{
				id: 'merge-test', stage: 'merge_test', builder_label: 'Claude p2', model: 'opus',
				family: 'claude', effort: 'high', account: 'p2', cost_usd: 1.27, verdict: 'PASS',
				tokens: { in: 12000, out: 480 }, review_age_s: 120,
				reason: 'Waiting on the combined checks', now: 'Running Vitest',
			}],
			freetier: { paused: true, daemon: { alive: false, pid_alive: false },
				digest: { at: new Date(Date.now() - 240000).toISOString(), line: null } },
		}) })
		const { $el } = await mount(Work)
		const p1 = $el.querySelector('[data-profile="p1"]')
		expect(p1).toBeTruthy()
		for (const text of ['0%', '95%', 'Wed 7:00 PM PT', 'Thu 4:00 AM PT']) {
			expect(p1.textContent).toContain(text)
		}
		const p2 = $el.querySelector('[data-profile="p2"]')
		expect(p2.textContent).toContain('Stale')
		expect(p2.querySelector('[role="progressbar"]')).toBeNull()
		for (const text of ['Slots 1/3', 'Reviews 1', 'Merge tests 1', 'Free lanes 0',
			'Cursor 64%', 'Composer trial 0/5', 'SuperGrok blocked', 'Today $0.00', 'This week $12.43']) {
			expect($el.textContent).toContain(text)
		}
		expect([...$el.querySelectorAll('[data-provider]')].map((el) => el.dataset.provider))
			.toEqual(['claude-p1', 'claude-p2', 'grok', 'codex', 'cursor'])
		const provider = $el.querySelector('[data-provider="claude-p1"]')
		expect(provider.dataset.state).toBe('amber')
		expect(provider.textContent).toContain('On hold')
		expect(provider.textContent).toContain('Thu 4:00 AM PT')
		expect($el.querySelector('[data-provider="claude-p2"]').dataset.state).toBe('stale')
		const needs = $el.querySelector('#work-needs')
		expect(needs.textContent).toContain('The free-tier queue daemon is down.')
		expect(needs.textContent).toContain('since Wed 6:00 PM PT')
		expect(needs.querySelectorAll('[data-verb="answer_needs_sarge"]')).toHaveLength(1)
		const card = $el.querySelector('.nc-tower-work-card')
		for (const text of ['Merge test', 'Claude p2 · opus', 'Family claude', 'Effort high', 'Account p2',
			'$1.27', '12000 input tokens', '480 output tokens', 'reviewed 2 min ago',
			'Waiting on the combined checks', 'Running Vitest']) {
			expect(card.textContent).toContain(text)
		}
		expect(card.querySelector('.nc-tower-work-verdict .nc-tower-chip').textContent).toContain('PASS')
		const free = $el.querySelector('#work-free-lanes')
		expect(free.textContent).toContain('Daemon dead')
		expect(free.textContent).toContain('Digest age 4 min')
		expect(free.textContent).toContain('Paused')
	})

	it('keeps absent measurements unknown and marks stale board readings', async () => {
		fetchBoard.mockResolvedValue(board({
			generated_at: new Date(Date.now() - 121000).toISOString(),
			claude: { five_hour: 0.2, seven_day: 0.1, profiles: { p1: { five_hour: 0.2, seven_day: null } } },
			pools: [{ id: 'cursor-pool', pct: 5, stale: true }, { id: 'composer-trial', count: null, limit: null }],
			providers: [{ id: 'codex', runs: 4, ok: 4, state: 'green' }],
			ledger: { today_usd: null, week_usd: null },
			freetier: { daemon: { alive: null }, digest: null },
			items: [{ id: 'unknown', stage: 'building', cost_usd: null, percent: null }],
		}))
		const { $el } = await mount(Work)
		expect($el.querySelector('[data-profile="p1"]').textContent).toContain('Stale')
		expect($el.querySelector('[data-profile="p2"]').textContent).toContain('Unknown')
		expect($el.querySelector('[data-provider="codex"]').dataset.state).toBe('stale')
		expect($el.querySelector('.nc-tower-work-header .nc-tower-usage')).toBeNull()
		expect($el.querySelector('.nc-tower-work-card [role="progressbar"]')).toBeNull()
		for (const text of ['Cursor 5%', 'Composer trial —/—', 'Today —', 'This week —', 'Daemon unknown', 'Digest age unknown', 'Cost —']) {
			expect($el.textContent).toContain(text)
		}
	})

	it('shows a live free-tier daemon and reads legacy Pacific digest timestamps', async () => {
		vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-03T03:04:00Z'))
		fetchBoard.mockResolvedValue(board({
			generated_at: '2026-12-03T03:04:00Z',
			freetier: { daemon: { alive: true }, digest: { at: '2026-12-02 19:00', line: 'No new jobs' } },
		}))
		const { $el } = await mount(Work)
		const free = $el.querySelector('#work-free-lanes')
		expect(free.textContent).toContain('Daemon alive')
		expect(free.textContent).toContain('Digest age 4 min')
	})

	it('shows a problem card title and stage, est and verified bars, and claimed text', async () => {
		const vm = await mount(Work)
		const card = [...vm.$el.querySelectorAll('.nc-tower-work-card')].find((el) => {
			return el.textContent.includes('Fix the doubled name on card 166')
		})
		expect(card).toBeTruthy()
		expect(card.textContent).toContain('Failed')
		expect(card.querySelector('.stage-failed')).toBeTruthy()
		expect(card.querySelector('.nc-tower-work-percent--est')).toBeTruthy()
		expect(card.textContent).toMatch(/~40% est\./)
		expect(card.textContent).toContain('2 claimed')
		expect(card.querySelector('.nc-tower-work-claimed')).toBeTruthy()

		const verified = [...vm.$el.querySelectorAll('.nc-tower-work-card')].find((el) => {
			return el.textContent.includes('Let a signed preflight be amended')
		})
		expect(verified.querySelector('.nc-tower-work-percent--verified')).toBeTruthy()
		expect(verified.textContent).toContain('33%')
		expect(verified.textContent).not.toMatch(/~33% est\./)
		expect(verified.textContent).toContain('1 claimed')
		expect(verified.textContent).toContain('Now: Editing the checklist')

		const estBar = card.querySelector('[role="progressbar"]')
		expect(estBar.getAttribute('aria-label')).toBe('Fix the doubled name on card 166, ~40% est.')
		expect(estBar.getAttribute('aria-valuenow')).toBe('40')
		const verifiedBar = verified.querySelector('[role="progressbar"]')
		expect(verifiedBar.getAttribute('aria-label')).toBe('Let a signed preflight be amended, 33%')
		expect(verifiedBar.getAttribute('aria-valuemin')).toBe('0')
		expect(verifiedBar.getAttribute('aria-valuemax')).toBe('100')
	})

	it('opens details with checklist states and a commit link only for a valid hash', async () => {
		const vm = await mount(Work)
		const card = [...vm.$el.querySelectorAll('.nc-tower-work-card')].find((el) => {
			return el.textContent.includes('Fix the doubled name on card 166')
		})
		expect(card.textContent).not.toContain('F1 shared helper')
		card.querySelector('.nc-tower-work-details').click()
		await Vue.nextTick()

		expect(card.textContent).toContain('F1 shared helper')
		expect(card.textContent).toContain('Timeline')
		expect(card.textContent).toContain('build')
		const states = [...card.querySelectorAll('.nc-tower-work-check')].map((el) => el.getAttribute('data-state'))
		expect(states).toEqual(['done', 'claimed', 'pending', 'dropped', 'claimed'])

		const links = [...card.querySelectorAll('a')]
		expect(links).toHaveLength(1)
		expect(links[0].getAttribute('href')).toBe('https://github.com/vdroners/nc-tower/commit/2e28ceb6a')
		expect(links[0].getAttribute('rel')).toBe('noopener noreferrer')
		expect(links[0].getAttribute('target')).toBe('_blank')
		expect(links[0].textContent).toBe('2e28ceb6a')
		expect(card.textContent).toContain('NOPE')
		expect(card.querySelector('a[href*="NOPE"]')).toBeNull()
	})

	it('shows the stale banner at 121 s and not at 119 s', async () => {
		const now = Date.parse('2026-11-30T20:00:00Z')
		vi.spyOn(Date, 'now').mockReturnValue(now)
		fetchBoard.mockResolvedValue(board({
			generated_at: new Date(now - 121 * 1000).toISOString(),
		}))
		const stale = await mount(Work)
		expect(stale.$el.querySelector('.nc-tower-verdict')).toBeTruthy()
		expect(stale.$el.textContent).toContain('stale')
		expect(stale.$el.textContent).toContain('121 s old')

		fetchBoard.mockResolvedValue(board({
			generated_at: new Date(now - 119 * 1000).toISOString(),
		}))
		const fresh = await mount(Work)
		expect(fresh.$el.querySelector('.nc-tower-verdict')).toBeNull()
		expect(fresh.$el.textContent).not.toContain('stale')
	})

	it('shows an error when the fetch rejects', async () => {
		fetchBoard.mockRejectedValue(new Error('board down'))
		const vm = await mount(Work)
		expect(vm.$el.textContent).toContain('board down')
		expect(sectionTitles(vm.$el)).toEqual([])
		expect(vm.$el.querySelector('.nc-tower-work-card')).toBeNull()
	})

	it('hides active cards with problems only and keeps the choice', async () => {
		const vm = await mount(Work)
		expect(vm.$el.textContent).toContain('NC Sim multi-vehicle infra')
		vm.$el.querySelector('.nc-tower-work-filter input').click()
		await Vue.nextTick()
		expect(vm.$el.textContent).not.toContain('NC Sim multi-vehicle infra')
		expect(vm.$el.textContent).toContain('Fix the doubled name on card 166')
		expect(JSON.parse(localStorage.getItem('nc-tower-work-filters-v1'))).toMatchObject({
			problemsOnly: true,
		})

		const again = await mount(Work)
		expect(again.$el.querySelector('.nc-tower-work-filter input').checked).toBe(true)
		expect(again.$el.textContent).not.toContain('NC Sim multi-vehicle infra')
		expect(again.$el.textContent).toContain('Fix the doubled name on card 166')
	})

	it('filters by builder and remembers the select', async () => {
		const vm = await mount(Work)
		const select = vm.$el.querySelector('.nc-tower-work-builder')
		select.value = 'OpenClaw · glm-4.7-flash'
		select.dispatchEvent(new Event('change'))
		await Vue.nextTick()
		expect(vm.$el.textContent).toContain('Fix the doubled name on card 166')
		expect(vm.$el.textContent).not.toContain('NC Sim multi-vehicle infra')
		expect(vm.$el.textContent).not.toContain('Let a signed preflight be amended')
		expect(JSON.parse(localStorage.getItem('nc-tower-work-filters-v1')).builder).toBe('OpenClaw · glm-4.7-flash')
	})

	it('collapses the queue after five rows until show all', async () => {
		const vm = await mount(Work)
		expect(vm.$el.textContent).toContain('Queue row 5')
		expect(vm.$el.textContent).not.toContain('Queue row 6')
		vm.$el.querySelector('.nc-tower-work-show-all').click()
		await Vue.nextTick()
		expect(vm.$el.textContent).toContain('Queue row 6')
	})

	/**
	 * Eleven busy lanes out of fourteen enabled, plus the rows the free section lists.
	 *
	 * @return {object}
	 */
	function freetierBoard() {
		const lanes = []
		for (let i = 0; i < 8; i++) {
			lanes.push({ id: `b${i}`, status: 'building', enabled: true, provider: 'openrouter' })
		}
		for (let i = 0; i < 3; i++) {
			lanes.push({ id: `r${i}`, status: i === 0 ? ' Reviewing ' : 'reviewing', enabled: true })
		}
		lanes.push({
			id: 'cooldown-lane',
			status: 'cooldown',
			enabled: true,
			trial: false,
			model: 'grok-4.7',
			provider: 'xai',
		})
		lanes.push({
			id: 'capped-lane',
			status: 'day-capped',
			enabled: true,
		})
		lanes.push({
			id: 'flint',
			status: 'idle',
			enabled: true,
			trial: true,
			model: 'openrouter/google/gemini-2.0-flash:free',
			provider: 'openrouter',
			job: 'ft-wb-ft5-vue',
			built: 4,
			failed: 2,
			gate_pass: 1,
			gate_fix: 3,
		})
		lanes.push({
			id: 'old',
			status: 'disabled',
			enabled: false,
			trial: true,
		})
		lanes.push(null)
		return board({
			freetier: {
				or_remaining: 808,
				or_limit: 1000,
				cooldowns: [
					{ id: 'nvidia', remaining_s: 240 },
					{ id: 'gemini', remaining_s: 1 },
					{ id: 'openrouter', remaining_s: 0 },
				],
				lanes,
				catalog: {
					age_s: 45,
					new: ['a', 'b'],
					dead: ['gone'],
					disabled: ['off'],
					proposed: [],
				},
				escalations: [{ id: 'job-esc', state: 'paid_wait' }],
				holds: [{ id: 'job-hold', state: 'hold_ready' }],
				digest: { line: 'lanes quiet overnight', at: '2026-11-30T08:00:00-08:00' },
			},
		})
	}

	it('renders free lanes, a trial badge, a status, and the OR chip', async () => {
		fetchBoard.mockResolvedValue(freetierBoard())
		const vm = await mount(Work)
		expect(sectionTitles(vm.$el)[0]).toBe('Free lanes')
		expect(vm.$el.textContent).toContain('Free 11/14 busy · OR 808/1000')
		expect(vm.$el.textContent).toContain('nvidia 4m')
		expect(vm.$el.textContent).toContain('google/gemini-2.0-flash:free')
		expect(vm.$el.textContent).not.toContain('openrouter/google/gemini-2.0-flash:free')

		const trial = vm.$el.querySelector('[data-badge="trial"]')
		expect(trial).toBeTruthy()
		expect(trial.textContent.trim()).toBe('trial')
		expect(vm.$el.querySelector('[data-badge="promoted"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-status="building"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-status="reviewing"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-status="idle"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-status="disabled"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-status="cooldown"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-status="day-capped"]')).toBeTruthy()

		const orChip = [...vm.$el.querySelectorAll('.nc-tower-chip')].find((el) => el.textContent.trim() === 'OR 808/1000')
		expect(orChip).toBeTruthy()
		expect(vm.$el.textContent).toContain('ft-wb-ft5-vue')
		expect(vm.$el.textContent).toContain('4 built')
		expect(vm.$el.textContent).toContain('2 failed')
		expect(vm.$el.textContent).toContain('1 gate pass')
		expect(vm.$el.textContent).toContain('3 fix')
		expect(vm.$el.textContent).toContain('catalog: +2 new, 1 dead, 1 disabled, 0 proposed')
		expect(vm.$el.textContent).toContain('age 45s')
		expect(vm.$el.textContent).toContain('job-esc · paid_wait')
		expect(vm.$el.textContent).toContain('job-hold · hold_ready')
		expect(vm.$el.textContent).toContain('lanes quiet overnight · 2026-11-30T08:00:00-08:00')

		const free = [...vm.$el.querySelectorAll('.nc-tower-section')].find((el) => {
			return el.querySelector('.nc-tower-section__title').textContent.trim() === 'Free lanes'
		})
		expect(free.classList.contains('nc-tower-section--open')).toBe(true)
		expect(free.querySelector('[data-verb]')).toBeNull()
		expect(free.querySelector('button[data-verb="fu_queue_pause"]')).toBeNull()
	})

	it('appends the free-lane summary on the phone header', async () => {
		setWidth(375)
		fetchBoard.mockResolvedValue(freetierBoard())
		const vm = await mount(Work)
		const line = vm.$el.querySelector('.nc-tower-work-header--compact')
		expect(line).toBeTruthy()
		expect(line.textContent).toContain('Slots 2/3')
		expect(line.textContent).toContain('Claude wk 92%')
		expect(line.textContent).toContain('2 problems')
		expect(line.textContent).toContain('Free 11/14 busy · OR 808/1000')
		expect(vm.$el.querySelector('.nc-tower-work-meter')).toBeNull()
	})

	it('still renders the page when freetier is missing', async () => {
		const vm = await mount(Work)
		expect(sectionTitles(vm.$el)).not.toContain('Free lanes')
		expect(vm.$el.textContent).toContain('Needs Sarge')
		expect(vm.$el.textContent).toContain('Slots 2/3')
		expect(vm.$el.querySelector('.nc-tower-work-card')).toBeTruthy()

		fetchBoard.mockResolvedValue(board({ freetier: null }))
		const empty = await mount(Work)
		expect(sectionTitles(empty.$el)).toEqual([
			'Lane grades',
			'Needs Sarge',
			'Problems',
			'Active',
			'Queued',
			'Done today',
		])
		expect(empty.$el.textContent).toContain('Fix the doubled name on card 166')
	})

	it('switches the compact header when the window is resized', async () => {
		setWidth(1200)
		const vm = await mount(Work)
		expect(vm.$el.classList.contains('nc-tower-work--phone')).toBe(false)
		expect(vm.$el.querySelector('.nc-tower-work-header--compact')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-work-meter')).toBeTruthy()

		setWidth(599)
		window.dispatchEvent(new Event('resize'))
		await Vue.nextTick()
		expect(vm.$el.classList.contains('nc-tower-work--phone')).toBe(true)
		const compact = vm.$el.querySelector('.nc-tower-work-header--compact')
		expect(compact).toBeTruthy()
		expect(compact.textContent).toContain('Slots 2/3')
		expect(compact.textContent).toContain('Claude wk 92%')
		expect(vm.$el.querySelector('.nc-tower-work-meter')).toBeNull()

		setWidth(600)
		window.dispatchEvent(new Event('resize'))
		await Vue.nextTick()
		expect(vm.$el.classList.contains('nc-tower-work--phone')).toBe(false)
		expect(vm.$el.querySelector('.nc-tower-work-header--compact')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-work-meter')).toBeTruthy()

		const work = findNamed(vm, 'Work')
		const remove = vi.spyOn(window, 'removeEventListener')
		vm.$destroy()
		expect(remove).toHaveBeenCalledWith('resize', work.onResize)
		remove.mockRestore()
	})

	it('hides an empty section and leaves Needs Sarge and Problems open when they have rows', async () => {
		const populated = await mount(Work)
		for (const title of ['Needs Sarge', 'Problems']) {
			const section = [...populated.$el.querySelectorAll('.nc-tower-section')].find((el) => {
				return el.querySelector('.nc-tower-section__title').textContent.trim() === title
			})
			expect(section).toBeTruthy()
			expect(section.classList.contains('nc-tower-section--open')).toBe(true)
		}

		fetchBoard.mockResolvedValue(board({
			needs_sarge: [],
			items: [{
				id: 'only-active',
				title: 'Only the active card',
				stage: 'building',
				builder_label: 'SuperGrok',
				model: 'grok-4.7',
				percent: 10,
				percent_kind: 'verified',
				elapsed_s: 60,
			}],
		}))
		const vm = await mount(Work)
		expect(sectionTitles(vm.$el)).toEqual(['Lane grades', 'Active'])
		expect(vm.$el.querySelector('#work-needs')).toBeNull()
		expect(vm.$el.querySelector('#work-problems')).toBeNull()
		expect(vm.$el.querySelector('#work-queued')).toBeNull()
		expect(vm.$el.querySelector('#work-done')).toBeNull()
		expect(vm.$el.textContent).toContain('Only the active card')
		const active = vm.$el.querySelector('#work-active')
		expect(active).toBeTruthy()
		expect(active.classList.contains('nc-tower-section--open')).toBe(true)
	})

	it('uses the phone layout at 375 px', async () => {
		setWidth(375)
		const vm = await mount(Work)
		expect(vm.$el.classList.contains('nc-tower-work--phone')).toBe(true)
		expect(vm.$el.querySelector('table')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-work-meter')).toBeNull()
		const line = vm.$el.querySelector('.nc-tower-work-header--compact')
		expect(line).toBeTruthy()
		expect(line.textContent).toContain('Slots 2/3')
		expect(line.textContent).toContain('Claude wk 92%')
		expect(line.textContent).toContain('2 problems')
		const details = vm.$el.querySelector('.nc-tower-work-details')
		expect(details).toBeTruthy()
		expect(getComputedStyle(details).minHeight).toBe('44px')
	})

	it('does not build markup from board text', async () => {
		const markup = '<img id="board-markup" src="x" alt="board markup">'
		fetchBoard.mockResolvedValue(board({
			needs_sarge: [{
				id: 'ask-markup',
				type: 'ask',
				question: markup,
				options: [markup],
				asked_at: '1:20 PM PT',
			}],
			items: [{
				id: 'markup-card',
				title: markup,
				stage: 'building',
				builder_label: markup,
				model: 'grok-4.7',
				branch: markup,
				why: markup,
				percent: 10,
				percent_kind: 'verified',
				now: markup,
				verdict: markup,
				elapsed_s: 60,
				attempts: [{ kind: 'build', n: 1, status: 'failed', verdict: markup }],
				checklist: [{ label: markup, state: 'pending' }],
			}],
		}))
		const vm = await mount(Work)
		expect(vm.$el.querySelector('#board-markup')).toBeNull()

		const ask = vm.$el.querySelector('.nc-tower-work-ask__question')
		expect(ask).toBeTruthy()
		expect(ask.textContent).toBe(markup)
		expect(ask.innerHTML).toContain('&lt;img')
		expect(ask.querySelector('img')).toBeNull()
		const option = vm.$el.querySelector('.nc-tower-work-ask__options li')
		expect(option.textContent.trim()).toBe(markup)
		expect(option.innerHTML).toContain('&lt;img')
		expect(option.querySelector('img')).toBeNull()

		const card = [...vm.$el.querySelectorAll('.nc-tower-work-card')].find((el) => {
			const title = el.querySelector('.nc-tower-work-card__title')
			return title && title.textContent === markup
		})
		expect(card).toBeTruthy()
		const title = card.querySelector('.nc-tower-work-card__title')
		expect(title.innerHTML).toContain('&lt;img')
		expect(title.children).toHaveLength(0)
		expect(card.querySelector('.nc-tower-work-branch').textContent).toBe(markup)
		expect(card.querySelector('.nc-tower-work-why').textContent).toBe(markup)
		expect(card.querySelector('.nc-tower-work-now').textContent).toContain(markup)
		expect(card.querySelector('.nc-tower-work-verdict').textContent).toBe(markup)
		expect(card.querySelector('.nc-tower-work-builder-line').textContent).toContain(markup)
		const bar = card.querySelector('[role="progressbar"]')
		expect(bar.getAttribute('aria-label')).toBe(`${markup}, 10%`)
		expect(bar.querySelector('img')).toBeNull()
		const builderOption = [...vm.$el.querySelectorAll('.nc-tower-work-builder option')].find((el) => {
			return el.textContent.includes('<img id="board-markup"')
		})
		expect(builderOption).toBeTruthy()
		expect(builderOption.querySelector('img')).toBeNull()

		expect(card.querySelector('.nc-tower-work-check')).toBeNull()
		card.querySelector('.nc-tower-work-details').click()
		await Vue.nextTick()
		const check = card.querySelector('.nc-tower-work-check__label')
		expect(check.textContent).toBe(markup)
		expect(check.innerHTML).toContain('&lt;img')
		expect(card.querySelector('.nc-tower-work-attempts').textContent).toContain(markup)
		expect(vm.$el.querySelector('#board-markup')).toBeNull()
		expect(card.querySelector('img')).toBeNull()
	})

	it('badges the Work tab from the mounted page only', async () => {
		const vm = await mount(App, { page: 'work' })
		const labels = [...vm.$el.querySelectorAll('.nc-tower-nav__tab-label')].map((el) => el.textContent.trim())
		expect(labels.indexOf('Work')).toBe(labels.indexOf('Ops') + 1)
		const workTab = [...vm.$el.querySelectorAll('.nc-tower-nav__tab')].find((el) => el.textContent.includes('Work'))
		expect(workTab.getAttribute('href')).toContain('nc_tower/work')
		const badge = vm.$el.querySelector('.nc-tower-nav__badge')
		expect(badge).toBeTruthy()
		expect(badge.textContent.trim()).toBe('2')
		expect(fetchBoard).toHaveBeenCalled()
	})
})
