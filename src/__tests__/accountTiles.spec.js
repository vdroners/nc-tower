/**
 * Work page Accounts tiles (WP-U3-TILES). Every case mounts the component
 * (or the Work view) and asserts on the rendered DOM.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import AccountTiles from '../components/work/AccountTiles.vue'
import { fetchBoard } from '../services/workboard.js'
import Work from '../views/Work.vue'

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return { ...actual, fetchBoard: vi.fn() }
})

const mounted = []

function windows(five, week) {
	return [
		{ label: '5 h', pct: five, resets_at: '2026-12-05T11:40:00-08:00' },
		{ label: 'Weekly', pct: week, resets_at: '2026-12-08T04:00:00-08:00' },
	]
}

function accounts() {
	return [
		{ id: 'free', label: 'Free lanes', plan: 'Free', state: 'ok', concurrency: { used: 6 }, windows: [], overage: { state: 'on', capable: true } },
		{ id: 'supergrok', label: 'SuperGrok', plan: 'SuperGrok', state: 'warn', concurrency: { used: 0 }, windows: windows(10, 20), overage: { state: 'off', capable: false } },
		{ id: 'cursor', label: 'Cursor', plan: 'Cursor', state: 'ok', concurrency: { used: 2, max: 5 }, windows: windows(30, 40), overage: { state: 'off', capable: true } },
		{ id: 'codex', label: 'Codex', plan: 'Codex', state: 'crit', concurrency: { used: 1, max: 1 }, windows: windows(50, 60), overage: { state: 'expiring', capable: true, until: '2026-12-05T10:00:00-08:00', remaining_s: 600 } },
		{ id: 'codex_p2', label: 'Codex p2', plan: 'Codex', state: 'unknown', concurrency: { used: 1, max: 1 }, windows: [{ label: 'usage', pct: null, resets_at: null }], jobs: { today: null, ok: null, failed: null }, usage: { jobs: null }, overage: null },
		{ id: 'p2', label: 'Claude p2', plan: 'Pro', state: 'ok', concurrency: { used: 1, max: 1 }, windows: windows(70, 80), overage: { state: 'on', capable: true, remaining_s: 7200 } },
		{ id: 'p1', label: 'Claude p1', plan: 'Team', state: 'amber', concurrency: { used: 1, max: 1 }, windows: windows(5, 92), overage: { state: 'on', capable: true } },
	]
}

// Before the fixtures' reset times, so the older cases read as live.
const BEFORE_RESETS = Date.parse('2026-12-05T09:00:00-08:00')

function mountTiles(props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(AccountTiles, { props: { now: BEFORE_RESETS, ...props } }) }).$mount(el)
	mounted.push(vm)
	return vm
}

afterEach(() => {
	while (mounted.length) {
		mounted.pop().$destroy()
	}
	document.body.innerHTML = ''
})

describe('AccountTiles', () => {
	it('renders seven tiles in plan order with labels, plan and running/limit', () => {
		const el = mountTiles({ board: { accounts: accounts() } }).$el
		const tiles = [...el.querySelectorAll('[data-account]')]
		expect(tiles.map((t) => t.dataset.account)).toEqual(['p1', 'p2', 'codex', 'codex_p2', 'cursor', 'supergrok', 'free'])
		const by = (id) => el.querySelector(`[data-account="${id}"]`)
		expect(by('p1').textContent).toContain('Claude p1')
		expect(by('p1').querySelector('[data-plan]').textContent).toBe('Team')
		expect(by('p2').querySelector('[data-plan]').textContent).toBe('Pro')
		expect(by('p1').querySelector('[data-fact="concurrency"]').textContent).toContain('1/1')
		expect(by('cursor').querySelector('[data-fact="concurrency"]').textContent).toContain('2/5')
		expect(by('free').querySelector('[data-fact="concurrency"]').textContent).toContain('6 running')
	})

	it('shows a visible state dot per tile that follows the account state', () => {
		const el = mountTiles({ board: { accounts: accounts() } }).$el
		const dot = (id) => el.querySelector(`[data-account="${id}"] .nc-tower-dot`)
		expect(dot('p2')).not.toBeNull()
		expect(dot('p2').className).toContain('nc-tower-dot--ok')
		expect(dot('codex').className).toContain('nc-tower-dot--crit')
		expect(dot('p1').className).toContain('nc-tower-dot--warn')
		expect(el.querySelectorAll('.nc-tower-dot')).toHaveLength(7)
	})

	it('shows 5 h and weekly windows with reset times in PT', () => {
		const el = mountTiles({ board: { accounts: accounts() } }).$el
		const rows = [...el.querySelectorAll('[data-account="p2"] [data-window]')]
		expect(rows).toHaveLength(2)
		expect(rows[0].textContent).toContain('5 h')
		expect(rows[0].textContent).toContain('Sat 11:40 AM PT')
		expect(rows[1].textContent).toContain('Weekly')
		expect(rows[1].textContent).toContain('Tue 4:00 AM PT')
	})

	it('p1 is Overage: never with no button even if the board says on; free has no overage control', () => {
		const el = mountTiles({ board: { accounts: accounts() } }).$el
		const p1 = el.querySelector('[data-account="p1"]')
		expect(p1.querySelector('[data-overage]').textContent).toContain('Overage: never')
		expect(p1.querySelector('button')).toBeNull()
		expect(el.querySelector('[data-account="free"] [data-overage]')).toBeNull()
		expect(el.querySelector('[data-account="free"]').textContent).not.toContain('Overage')
		expect(el.querySelector('[data-account="codex"] [data-overage]').textContent).toContain('ending soon')
		expect(el.querySelector('[data-account="codex"] [data-overage]').textContent).toContain('10 min left')
		expect(el.querySelector('[data-account="p2"] [data-overage]').textContent).toContain('2 h 0 min left')
	})

	it('a stale board turns every dot grey and marks percentages old', () => {
		const el = mountTiles({ board: { accounts: accounts() }, stale: true }).$el
		expect(el.querySelectorAll('.nc-tower-dot--idle')).toHaveLength(7)
		expect(el.querySelector('[data-account="p2"] [data-window]').textContent).toContain('(old)')
	})

	it('missing data reads "no reading", not zero; an empty board shows a note', () => {
		const el = mountTiles({ board: { accounts: [{ id: 'p2', label: 'Claude p2', windows: [{ label: '5 h' }] }] } }).$el
		expect(el.querySelector('[data-fact="concurrency"]').textContent).toContain('no reading')
		expect(el.querySelector('[data-window]').textContent).toContain('no reading')
		expect(el.querySelector('[data-overage]').textContent).toContain('no reading')
		const empty = mountTiles({ board: { accounts: [] } }).$el
		expect(empty.textContent).toContain('not reported yet')
		expect(empty.querySelector('[data-account]')).toBeNull()
	})

	it('desktop lays seven tiles out in three columns; a phone stacks them', () => {
		const wide = mountTiles({ board: { accounts: accounts() }, phone: false }).$el.querySelector('.nc-tower-accounts__grid')
		const cols = Number(wide.dataset.columns)
		expect(cols).toBe(3)
		expect(wide.style.gridTemplateColumns).toBe('repeat(3, minmax(0, 1fr))')
		expect(Math.ceil(wide.children.length / cols)).toBe(3)
		expect(cols).not.toBe(6)
		const narrow = mountTiles({ board: { accounts: accounts() }, phone: true }).$el.querySelector('.nc-tower-accounts__grid')
		expect(narrow.dataset.columns).toBe('1')
		expect(narrow.style.gridTemplateColumns).toBe('repeat(1, minmax(0, 1fr))')
	})
})

describe('AccountTiles per-profile cards and honest readings', () => {
	const tileOf = (list, id, props = {}) => mountTiles({ board: { accounts: list }, ...props }).$el.querySelector(`[data-account="${id}"]`)

	it('Codex p2 has its own card that reads "no reading", never 0', () => {
		const t = tileOf(accounts(), 'codex_p2')
		expect(t.textContent).toContain('Codex p2')
		expect(t.querySelector('[data-fact="usage"]').textContent).toContain('Jobs no reading')
		expect(t.querySelector('[data-window]').textContent).toContain('no reading')
		expect(t.querySelector('[data-overage]').textContent).toContain('Overage: no reading')
		expect(t.querySelector('[data-fact="concurrency"]').textContent).toContain('1/1')
		expect(tileOf(accounts(), 'codex').querySelector('[data-note]').textContent).toContain('both Codex profiles')
	})

	it('both Antigravity profiles get cards in order that read "no reading"', () => {
		const card = (id, label) => ({ id, label, plan: 'Antigravity', concurrency: { used: 0, max: 1 }, windows: [{ label: 'usage', pct: null, resets_at: null }], jobs: { today: null, ok: null, failed: null }, usage: { jobs: null }, overage: null })
		const list = [...accounts(), card('agy_p2', 'Antigravity p2'), card('google_agy', 'Antigravity')]
		const el = mountTiles({ board: { accounts: list } }).$el
		expect([...el.querySelectorAll('[data-account]')].map((t) => t.dataset.account))
			.toEqual(['p1', 'p2', 'codex', 'codex_p2', 'google_agy', 'agy_p2', 'cursor', 'supergrok', 'free'])
		for (const id of ['google_agy', 'agy_p2']) {
			const t = el.querySelector(`[data-account="${id}"]`)
			expect(t.querySelector('[data-fact="usage"]').textContent).toContain('Jobs no reading')
			expect(t.querySelector('[data-fact="concurrency"]').textContent).toContain('0/1')
		}
	})

	it('shows ok and failed job counts', () => {
		const list = accounts().map((a) => (a.id === 'p2' ? { ...a, jobs: { today: 5, ok: 3, failed: 1 }, usage: { jobs: 5 } } : a))
		expect(tileOf(list, 'p2').querySelector('[data-fact="usage"]').textContent).toContain('Jobs 5 (ok 3, failed 1)')
	})

	it('a passed reset says so with its age instead of a reset time or bar', () => {
		const t = tileOf(accounts(), 'p2', { now: Date.parse('2026-12-23T11:40:00-08:00') })
		const rows = t.querySelectorAll('[data-window]')
		expect(rows[0].textContent).toContain('reset passed, no new reading (18 d ago)')
		expect(rows[1].textContent).toContain('reset passed, no new reading (15 d ago)')
		expect(rows[0].textContent).not.toContain('70%')
		expect(rows[0].textContent).not.toContain('resets Sat')
	})

	it('an unknown slot limit is labelled; free lanes have none to report', () => {
		const list = accounts().map((a) => (a.id === 'p2' ? { ...a, concurrency: { used: 2, max: null } } : a))
		expect(tileOf(list, 'p2').querySelector('[data-fact="concurrency"]').textContent).toContain('2 running (limit: no reading)')
		expect(tileOf(list, 'free').querySelector('[data-fact="concurrency"]').textContent).not.toContain('no reading')
	})
})

describe('AccountTiles figures and stale overage', () => {
	const real = {
		usage: { pct: 42, jobs: 7, tokens: 12345, overage_usd: 1.5 },
		cost: { today_usd: 2.25, week_usd: 9.5, overage_usd: 1.5, estimate_usd: 3.1, estimate_label: 'actual' },
	}
	it('shows real percent, jobs, tokens and dollars on the tile', () => {
		const list = accounts().map((a) => (a.id === 'p2' ? { ...a, ...real } : a))
		const el = mountTiles({ board: { accounts: list } }).$el
		const t = el.querySelector('[data-account="p2"]')
		expect(t.querySelector('[data-fact="usage"]').textContent).toContain('42%')
		expect(t.querySelector('[data-fact="usage"]').textContent).toContain('Jobs 7')
		expect(t.querySelector('[data-fact="usage"]').textContent).toContain('Tokens 12345')
		expect(t.querySelector('[data-fact="cost"]').textContent).toContain('Today $2.25')
		expect(t.querySelector('[data-fact="cost"]').textContent).toContain('Week $9.50')
		expect(t.querySelector('[data-fact="cost"]').textContent).toContain('Overage $1.50')
	})
	it('null real dollars stay "no reading" while the estimate line says estimate', () => {
		const list = accounts().map((a) => (a.id === 'p2'
			? { ...a, usage: { pct: null, jobs: 0, tokens: null }, cost: { today_usd: null, week_usd: null, overage_usd: null, estimate_usd: 4.2, estimate_label: 'actual' } }
			: a))
		const el = mountTiles({ board: { accounts: list } }).$el
		const t = el.querySelector('[data-account="p2"]')
		expect(t.querySelector('[data-fact="cost"]').textContent).toContain('Today no reading')
		expect(t.querySelector('[data-fact="cost"]').textContent).toContain('Week no reading')
		expect(t.querySelector('[data-fact="usage"]').textContent).toContain('Tokens no reading')
		const est = t.querySelector('[data-fact="estimate"]')
		expect(est.textContent).toContain('estimate')
		expect(est.textContent).toContain('$4.20')
		expect(est.textContent).not.toContain('actual')
		expect(el.querySelector('[data-account="free"] [data-fact="estimate"]')).toBeNull()
	})
	it('stale board marks the overage countdown and until time (old)', () => {
		const list = accounts().map((a) => (a.id === 'p2' ? { ...a, overage: { state: 'on', capable: true, until: '2026-12-05T10:00:00-08:00', remaining_s: 7200 } } : a))
		const live = mountTiles({ board: { accounts: list } }).$el.querySelector('[data-account="p2"] [data-overage]')
		expect(live.textContent).toContain('2 h 0 min left')
		expect(live.textContent).not.toContain('(old)')
		const old = mountTiles({ board: { accounts: list }, stale: true }).$el
		const row = old.querySelector('[data-account="p2"] [data-overage]')
		expect(row.textContent).toContain('2 h 0 min left (old)')
		expect(row.textContent).toMatch(/until .*\(old\)/)
		const p1 = old.querySelector('[data-account="p1"] [data-overage]')
		expect(p1.textContent).toContain('Overage: never')
		expect(p1.textContent).not.toContain('left')
	})
})

describe('Work view placement', () => {
	async function mountWork(width) {
		Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: width })
		fetchBoard.mockReset()
		fetchBoard.mockResolvedValue({ schema: 1, generated_at: new Date().toISOString(), items: [], accounts: accounts() })
		const el = document.createElement('div')
		document.body.appendChild(el)
		const vm = new Vue({ render: (h) => h(Work) }).$mount(el)
		mounted.push(vm)
		await vi.waitFor(() => {
			if (!vm.$el.querySelector('.nc-tower-accounts__grid')) {
				throw new Error('accounts grid not rendered')
			}
		})
		return vm.$el
	}

	it('at 1400 px the Work page shows the grid as 3 columns', async () => {
		const el = await mountWork(1400)
		const grid = el.querySelector('.nc-tower-accounts__grid')
		expect(grid.dataset.columns).toBe('3')
		expect(grid.children).toHaveLength(7)
		expect(el.querySelectorAll('.nc-tower-account-tile .nc-tower-dot')).toHaveLength(7)
	})

	it('at 400 px the Work page stacks the tiles', async () => {
		const el = await mountWork(400)
		expect(el.querySelector('.nc-tower-accounts__grid').dataset.columns).toBe('1')
	})
})
