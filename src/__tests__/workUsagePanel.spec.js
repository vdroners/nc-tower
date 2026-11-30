import { describe, expect, it } from 'vitest'
import Vue from 'vue'
import WorkUsagePanel from '../components/WorkUsagePanel.vue'
import { ledgerInfo, providerRows, sliceRows, usagePanel } from '../services/workUsage.js'
import { board } from './workUsageFixtures.js'

/**
 * The Work tab usage panel. The board payloads are the schema-1 shapes the
 * sidecar allowlist actually passes through: providers with sidecar field
 * names, a ledger, and per-item cost roll-up keys. A field the board does
 * not have must stay "—" rather than becoming zero.
 */

const mounted = []

/**
 * @param {object} payload board
 * @return {object} mounted root
 */
async function mount(payload) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(WorkUsagePanel, { props: { board: payload } }),
	}).$mount(el)
	mounted.push(vm)
	await Vue.nextTick()
	return vm
}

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
			state: 'amber',
			level: 'warn',
		})
		// 0.60 from two build rows + 0.30 from one gate row.
		expect(panel.toMergeTotalText).toBe('$0.90')
		expect(panel.ledger.todayText).toBe('$1.85')
		expect(panel.ledger.savedText).toBe('$4.50')
		expect(panel.slices).toHaveLength(2)
		expect(panel.slices[0]).toMatchObject({
			id: 'wb-c1-view',
			toMergeText: '$0.60',
			perPassedText: '$0.20',
		})
		expect(panel.slices[1].toMergeText).toBe('—')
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
		expect(panel.toMergeTotalText).toBe('—')
		expect(board).not.toBeNull()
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

	it('renders the strip and the table, with no new command buttons', async () => {
		const vm = await mount(board())
		const strip = [...vm.$el.querySelectorAll('.nc-tower-work-provider')]
		expect(strip).toHaveLength(4)
		expect(strip[0].getAttribute('data-provider')).toBe('zai')
		expect(strip[0].textContent).toContain('back-off now')

		const rows = [...vm.$el.querySelectorAll('tbody tr')]
		expect(rows).toHaveLength(2)
		expect(rows[0].textContent).toContain('$0.60')
		expect(rows[1].textContent).toContain('$0.15')
		expect(vm.$el.querySelector('tfoot').textContent).toContain('$0.90')
		expect(vm.$el.textContent).toContain('Saved $4.50')

		const partial = await mount(board({ ledger: { saved_usd: 1.0, partial: true } }))
		expect(partial.$el.textContent).toContain('Saved: partial')
		expect(partial.$el.textContent).not.toContain('$1.00')
		expect(partial.$el.querySelectorAll('button')).toHaveLength(0)
	})
})