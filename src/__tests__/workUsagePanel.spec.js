/**
 * The Work tab usage panel.
 *
 * View-model cases (usagePanel, providerRows, sliceRows, ledgerInfo) stay
 * pure: they import the helpers and the fixtures only. The panel cases
 * mount WorkUsagePanel with Vue.$mount, the same way workView.spec.js and
 * workControls.spec.js mount Work, and assert on the rendered DOM. Searching
 * the SFC source is not a stand-in for that.
 *
 * The board payloads are the schema-1 shapes the sidecar allowlist passes
 * through (sidecar/workboard.py): providers with sidecar field names, a
 * ledger, and per-item cost roll-up keys. A field the board does not have
 * must stay "—" rather than becoming zero. A board with no ledger omits the
 * ledger block, so Today / This week / Saved are not a row of em dashes.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import WorkUsagePanel from '../components/WorkUsagePanel.vue'
import { fetchBoard } from '../services/workboard.js'
import { ledgerInfo, providerRows, sliceRows, usagePanel } from '../services/workUsage.js'
import Work from '../views/Work.vue'
import { board } from './workUsageFixtures.js'

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return {
		...actual,
		fetchBoard: vi.fn(),
	}
})

const mounted = []

describe('usagePanel', () => {
	it('rolls up a full board: health strip, ledger, and $ to merge per slice', () => {
		const panel = usagePanel(board())
		expect(panel.providers).toHaveLength(4)
		expect(panel.providers.map((row) => row.id)).toEqual(['zai', 'gemini', 'nvidia', 'openrouter'])
		expect(panel.providers[0]).toMatchObject({
			runsText: '9/12 ok',
			rateLimitsText: '3 rate limits',
			timeoutsText: '1 timeout',
			lastSuccessText: 'last success 2026-11-30T13:40:00-08:00',
			backoffText: 'back-off now',
			emptyRepliesText: '2 empty replies',
			state: 'amber',
			level: 'warn',
		})
		expect(panel.providers[1].emptyRepliesText).toBeNull()
		expect(panel.providers[1].backoffText).toBeNull()
		// 0.60 is the slice that actually carries a figure; the total sums
		// only the slices with one, so an unmerged slice cannot inflate it.
		expect(panel.toMergeTotalText).toBe('$0.60')
		expect(panel.ledger.todayText).toBe('$1.85')
		expect(panel.ledger.weekText).toBe('$9.40')
		expect(panel.ledger.savedText).toBe('$4.50')
		expect(panel.slices).toHaveLength(2)
		expect(panel.slices[0]).toMatchObject({
			id: 'wb-c1-view',
			toMergeText: '$0.60',
			perPassedText: '$0.20',
			effortText: '2 builds · 1 gate · 1 rerun · 1 merge test',
		})
		expect(panel.slices[1].effortText).toBeNull()
		// No $ to merge yet for the queued slice: honest em dash, not $0.00.
		expect(panel.slices[1].toMergeText).toBe('—')
		expect(panel.slices[1].perPassedText).toBe('$0.15')
		expect(panel.any).toBe(true)
	})

	it('says the saved total is partial when token totals are incomplete', () => {
		const panel = usagePanel(board({ ledger: { today_usd: 2.0, saved_usd: 1.0, partial: true } }))
		expect(panel.ledger.partial).toBe(true)
		expect(panel.ledger.savedText).toBe('partial')
		expect(panel.ledger.savedText).not.toBe('$1.00')
	})

	it('keeps an honest empty state when the board carries no usage data', () => {
		const panel = usagePanel(board({ providers: [], ledger: null, items: [] }))
		expect(panel.any).toBe(false)
		expect(panel.hasProviders).toBe(false)
		expect(panel.hasSlices).toBe(false)
		expect(panel.hasLedger).toBe(false)
		expect(panel.toMergeTotalText).toBe('—')
	})

	it('reads back-off now and omits empty replies when that count is absent', () => {
		const rows = providerRows({
			providers: [
				{ id: 'gemini', runs: 8, ok: 8, backoff_now: true },
				{ id: 'nvidia', runs: 4, ok: 4, backoff_now: false },
			],
		})
		expect(rows[0]).toMatchObject({
			state: 'amber',
			backoffText: 'back-off now',
			emptyRepliesText: null,
		})
		expect(rows[1].backoffText).toBeNull()
		expect(rows[1].state).toBe('green')
		expect(providerRows({ providers: [{ id: 'zai', runs: 1, ok: 1, empty_replies: 0 }] })[0].emptyRepliesText).toBeNull()
	})

	it('keeps a slice that has roll-up counts but no dollar yet', () => {
		const rows = sliceRows({
			items: [{ id: 'a', title: 'A', builds: 1, gates: 0, reruns: 0 }],
		})
		expect(rows).toHaveLength(1)
		expect(rows[0]).toMatchObject({
			toMergeText: '—',
			perPassedText: '—',
			costText: '—',
			effortText: '1 build · 0 gates · 0 reruns',
		})
	})

	it('shows unknown, never zero, for a provider with no counts', () => {
		const rows = providerRows({ providers: [{ id: 'zai', last_success: '2026-11-30T12:00:00-08:00' }] })
		expect(rows).toHaveLength(1)
		expect(rows[0]).toMatchObject({
			state: 'unknown',
			level: 'idle',
			runsText: '—',
			runs: null,
			rateLimitsText: null,
		})
	})

	it('drops junk rows and non-numeric counts instead of inventing figures', () => {
		expect(providerRows({ providers: ['nope', { runs: 4 }] })).toHaveLength(0)
		expect(sliceRows({ items: [{ id: 'a', title: 'A', to_merge_usd: '1.5' }] })).toMatchObject([
			{ toMergeText: '$1.50' },
		])
		expect(ledgerInfo({ ledger: { week_usd: null } }).weekText).toBe('—')
		expect(usagePanel(null).any).toBe(false)
	})

	it('reads a board-level roll-up map keyed by item id', () => {
		const rows = sliceRows({
			items: [{ id: 'a', title: 'A' }],
			rollup: { a: { to_merge_usd: 2.5, usd_per_verified_item: 0.5 } },
		})
		expect(rows).toHaveLength(1)
		expect(rows[0]).toMatchObject({
			id: 'a',
			title: 'A',
			toMergeText: '$2.50',
			perPassedText: '$0.50',
		})
	})
})

/**
 * @param {object} vnode
 * @param {Set<object>} seen
 * @param {Array<object>} found
 */
function collectClicks(vnode, seen, found) {
	if (!vnode || typeof vnode !== 'object' || seen.has(vnode)) {
		return
	}
	seen.add(vnode)
	const data = vnode.data || {}
	const on = data.on || {}
	const nativeOn = data.nativeOn || {}
	if (typeof on.click === 'function' || typeof nativeOn.click === 'function') {
		found.push(vnode)
	}
	for (const child of vnode.children || []) {
		collectClicks(child, seen, found)
	}
	const nested = vnode.componentInstance && vnode.componentInstance._vnode
	if (nested) {
		collectClicks(nested, seen, found)
	}
}

/**
 * @param {object} vm mounted root
 * @return {Array<object>} vnodes in this tree that listen for click
 */
function clickHandlers(vm) {
	const found = []
	collectClicks(vm._vnode, new Set(), found)
	return found
}

/**
 * Mount WorkUsagePanel the way workView.spec.js mounts Work: a root Vue
 * instance and Vue.$mount, then the rendered DOM.
 *
 * @param {object} [props]
 * @return {object} the root instance; its $el is the panel
 */
function mountPanel(props = {}) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(WorkUsagePanel, { props }),
	}).$mount(el)
	mounted.push(vm)
	return vm
}

/**
 * @param {object} root
 * @param {string} name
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
 * @param {object} payload board fetchBoard resolves
 * @return {Promise<object>}
 */
async function mountWork(payload) {
	fetchBoard.mockReset()
	fetchBoard.mockResolvedValue(payload)
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(Work),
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

describe('WorkUsagePanel', () => {
	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) {
				vm.$el.remove()
			}
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('renders the health strip with runs, ok, and back-off when present', () => {
		const vm = mountPanel({ board: board() })
		const rows = [...vm.$el.querySelectorAll('.nc-tower-work-provider')]
		expect(rows.map((row) => row.getAttribute('data-provider'))).toEqual([
			'zai', 'gemini', 'nvidia', 'openrouter',
		])

		const zai = vm.$el.querySelector('[data-provider="zai"]')
		expect(zai.getAttribute('data-state')).toBe('amber')
		expect(zai.querySelector('.nc-tower-work-provider__runs').textContent).toBe('9/12 ok')
		expect(zai.textContent).toContain('3 rate limits')
		expect(zai.textContent).toContain('1 timeout')
		expect(zai.textContent).toContain('2 empty replies')
		expect(zai.textContent).toContain('last success 2026-11-30T13:40:00-08:00')
		expect(zai.querySelector('.nc-tower-work-provider__backoff').textContent).toBe('back-off now')

		const gemini = vm.$el.querySelector('[data-provider="gemini"]')
		expect(gemini.querySelector('.nc-tower-work-provider__runs').textContent).toBe('8/8 ok')
		expect(gemini.querySelector('.nc-tower-work-provider__backoff')).toBeNull()
		expect(gemini.textContent).not.toContain('empty repl')

		const flagged = mountPanel({
			board: board({
				providers: [{ id: 'gemini', runs: 8, ok: 8, backoff_now: true }],
				ledger: null,
				items: [],
			}),
		})
		expect(flagged.$el.querySelector('.nc-tower-work-provider__backoff').textContent).toBe('back-off now')
	})

	it('renders $ to merge, an em dash when a slice has no figure, and the totals row', () => {
		const vm = mountPanel({ board: board() })
		const table = vm.$el.querySelector('table')
		expect(table).toBeTruthy()
		expect(table.querySelector('thead').textContent).toContain('$ to merge')

		const withFigure = vm.$el.querySelector('[data-slice="wb-c1-view"]')
		const figureCells = withFigure.querySelectorAll('td')
		expect(figureCells[1].textContent).toContain('$0.60')
		expect(figureCells[1].textContent).toContain('2 builds · 1 gate · 1 rerun · 1 merge test')

		const withoutFigure = vm.$el.querySelector('[data-slice="wb-c2-usage"]')
		expect(withoutFigure.querySelectorAll('td')[1].textContent.trim()).toBe('—')

		const totals = table.querySelector('tfoot tr')
		expect(totals.querySelector('th').textContent.trim()).toBe('All slices')
		expect(totals.querySelector('td').textContent.trim()).toBe('$0.60')
	})

	it('renders $ per passed item on each slice', () => {
		const vm = mountPanel({ board: board() })
		const table = vm.$el.querySelector('table')
		expect(table.querySelector('thead').textContent).toContain('$ per passed item')
		expect(vm.$el.querySelector('[data-slice="wb-c1-view"]').querySelectorAll('td')[2].textContent.trim()).toBe('$0.20')
		expect(vm.$el.querySelector('[data-slice="wb-c2-usage"]').querySelectorAll('td')[2].textContent.trim()).toBe('$0.15')
	})

	it('renders the ledger figures when the board has a ledger', () => {
		const vm = mountPanel({ board: board() })
		const ledger = vm.$el.querySelector('.nc-tower-work-usage__ledger')
		expect(ledger).toBeTruthy()
		expect(ledger.textContent).toContain('Today $1.85')
		expect(ledger.textContent).toContain('This week $9.40')
		expect(ledger.textContent).toContain('Saved $4.50')
	})

	it('omits the ledger block when the board has no ledger', () => {
		const vm = mountPanel({ board: board({ ledger: null }) })
		expect(vm.$el.querySelector('.nc-tower-work-usage__strip')).toBeTruthy()
		expect(vm.$el.querySelector('.nc-tower-work-usage__ledger')).toBeNull()
		expect(vm.$el.textContent).not.toContain('Today')
		expect(vm.$el.textContent).not.toContain('This week')
		expect(vm.$el.textContent).not.toContain('Saved')
		expect(vm.$el.textContent).not.toContain('basis:')
	})

	it('still shows a partial ledger, which is a ledger', () => {
		const vm = mountPanel({
			board: board({
				providers: [],
				items: [],
				ledger: { partial: true },
			}),
		})
		const ledger = vm.$el.querySelector('.nc-tower-work-usage__ledger')
		expect(ledger).toBeTruthy()
		expect(ledger.textContent).toContain('Saved: partial (token totals incomplete)')
		expect(ledger.textContent).not.toContain('$1.00')
	})

	it('adds no buttons and no click handlers, so F keeps the Work tab controls', () => {
		const vm = mountPanel({ board: board() })
		expect(vm.$el.querySelectorAll('button')).toHaveLength(0)
		expect(vm.$el.querySelectorAll('a, input, select, textarea')).toHaveLength(0)
		expect(clickHandlers(vm)).toEqual([])
	})

	it('stacks slices on a phone so that width has no data table', () => {
		const vm = mountPanel({ board: board(), phone: true })
		expect(vm.$el.querySelector('table')).toBeNull()
		const cards = [...vm.$el.querySelectorAll('.nc-tower-work-usage__cards li')]
		expect(cards).toHaveLength(3)
		expect(cards[0].textContent).toContain('$ to merge $0.60')
		expect(cards[0].textContent).toContain('$ per passed item $0.20')
		expect(cards[1].textContent).toContain('$ to merge —')
		expect(cards[1].textContent).toContain('$ per passed item $0.15')
		expect(cards[2].textContent).toContain('All slices')
		expect(cards[2].textContent).toContain('$ to merge $0.60')
	})
})

describe('Work.vue usage placement', () => {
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

	// r2 ruling: the FU queue lane is gone. Usage stays above Next up.
	it('puts the usage panel above Next up', async () => {
		const vm = await mountWork(board())
		expect(vm.$el.querySelector('.nc-tower-work-queue-controls')).toBeNull()
		const order = [...vm.$el.querySelectorAll('.nc-tower-work-usage, .nc-tower-work-next')]
		expect(order).toHaveLength(2)
		expect(order[0].classList.contains('nc-tower-work-usage')).toBe(true)
		expect(order[1].classList.contains('nc-tower-work-next')).toBe(true)
		const panel = order[0]
		expect(panel.querySelector('[data-provider="zai"]')).toBeTruthy()
		expect(panel.querySelectorAll('button')).toHaveLength(0)
	})
})