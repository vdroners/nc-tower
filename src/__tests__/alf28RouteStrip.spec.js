import { afterEach, describe, expect, it } from 'vitest'
import Vue from 'vue'
import WorkHeader from '../components/work/WorkHeader.vue'
import { board } from './workUsageFixtures.js'
import { headerInfo } from '../services/workboard.js'

const mounted = []
const NOW = Date.parse('2026-12-03T18:00:00Z')

function mount(component, props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(component, { props }) }).$mount(el)
	mounted.push(vm)
	return vm
}

function freePanelStub() {
	return { show: false, freeLine: '', orText: '' }
}

/**
 * Route dicts in collector order: paid SuperGrok, Cursor, Claude, then free.
 * Figures match tools/workboard/routes.py (used/limit, pause reason, stale mark).
 */
function sampleRoutes() {
	return [
		{
			id: 'supergrok',
			label: 'SuperGrok',
			kind: 'paid',
			state: 'ok',
			used_text: '3',
			limit_text: '20',
			stale: false,
			cost_text: 'CLI-reported, $12.50 today, $40.00 wk, 4 runs',
		},
		{
			id: 'cursor',
			label: 'Cursor',
			kind: 'paid',
			state: 'warn',
			used_text: '40%',
			limit_text: '80% cap',
			stale: true,
			reason: 'reading older than its window',
			as_of_text: 'as of Wed 2 Dec 1 PM PT (stale)',
			cost_text: 'CLI-reported, unknown runs',
		},
		{
			id: 'claude',
			label: 'Claude',
			kind: 'paid',
			state: 'paused',
			reason: 'paused until Thu 3 Dec 4 AM PT',
			used_text: 'unknown',
			limit_text: 'unknown',
			stale: false,
		},
		{
			id: 'openrouter',
			label: 'OR',
			kind: 'free',
			state: 'ok',
			used_text: '800/1000 left',
			limit_text: '1000',
			stale: false,
		},
		{
			id: 'gemini',
			label: 'Gemini',
			kind: 'free',
			state: 'ok',
			used_text: '4 today',
			limit_text: 'unknown',
			stale: false,
		},
		{
			id: 'nvidia',
			label: 'Nvidia',
			kind: 'free',
			state: 'unknown',
			used_text: '0',
			limit_text: '0',
			stale: false,
			reason: 'no lanes for provider',
		},
	]
}

function headerWith(routes) {
	const payload = board()
	if (routes !== undefined) {
		payload.routes = routes
	}
	return headerInfo(payload, NOW)
}

describe('ALF-28 route strip (TU-routes-ui)', () => {
	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('hides the strip when routes are missing and does not show a zero', () => {
		const model = headerWith(undefined)
		expect(model.routes).toBeUndefined()
		const vm = mount(WorkHeader, { header: model, freePanel: freePanelStub() })
		expect(vm.$el.querySelector('[data-route-strip]')).toBeNull()
		expect(vm.$el.textContent).not.toContain('SuperGrok 0')
		expect(vm.$el.textContent).not.toContain('0 routes')
		expect(vm.$el.textContent).not.toMatch(/\broutes 0\b/)

		const empty = mount(WorkHeader, {
			header: { ...model, routes: [] },
			freePanel: freePanelStub(),
		})
		expect(empty.$el.querySelector('[data-route-strip]')).toBeNull()

		const junk = mount(WorkHeader, {
			header: { ...model, routes: [null, 'nope', 0] },
			freePanel: freePanelStub(),
		})
		expect(junk.$el.querySelector('[data-route-strip]')).toBeNull()
		expect(junk.$el.textContent).not.toContain('0 routes')

		const wrongType = headerInfo({ ...board(), routes: 'nope' }, NOW)
		expect(wrongType.routes).toBeUndefined()
		const hidden = mount(WorkHeader, { header: wrongType, freePanel: freePanelStub() })
		expect(hidden.$el.querySelector('[data-route-strip]')).toBeNull()
	})

	it('shows paused Claude, a stale warning, CLI-reported cost, and free providers', () => {
		const model = headerWith(sampleRoutes())
		expect(model.routes).toHaveLength(6)
		const vm = mount(WorkHeader, { header: model, freePanel: freePanelStub() })
		const chips = [...vm.$el.querySelectorAll('[data-route-strip]')]
		expect(chips.map((node) => node.getAttribute('data-route-id'))).toEqual([
			'supergrok', 'cursor', 'claude', 'openrouter', 'gemini', 'nvidia',
		])

		const claude = vm.$el.querySelector('[data-route-id="claude"]')
		expect(claude.getAttribute('data-route-state')).toBe('paused')
		expect(claude.textContent).toContain('paused until Thu 3 Dec 4 AM PT')
		expect(claude.textContent).not.toMatch(/\b0\b/)
		expect(claude.classList.contains('nc-tower-chip--ok')).toBe(false)

		const cursor = vm.$el.querySelector('[data-route-id="cursor"]')
		expect(cursor.getAttribute('data-route-stale')).toBe('true')
		expect(cursor.textContent).toContain('Cursor 40% [warn/stale]')
		expect(cursor.classList.contains('nc-tower-chip--ok')).toBe(false)
		expect(cursor.classList.contains('nc-tower-chip--warn')).toBe(true)
		expect(cursor.querySelector('.nc-tower-usage')).toBeNull()
		expect(cursor.getAttribute('title')).toContain('reading older than its window')
		expect(cursor.getAttribute('title')).toContain('PT')
		const cursorCost = cursor.querySelector('[data-route-cost]')
		expect(cursorCost.textContent).toContain('CLI-reported')
		expect(cursorCost.textContent).not.toMatch(/\b0\b/)

		const supergrok = vm.$el.querySelector('[data-route-id="supergrok"]')
		expect(supergrok.textContent).toContain('SuperGrok 3/20')
		expect(supergrok.querySelector('[data-route-cost]').textContent).toContain('CLI-reported')
		expect(supergrok.querySelector('.nc-tower-usage')).toBeNull()
		expect(supergrok.classList.contains('nc-tower-chip--ok')).toBe(true)

		expect(vm.$el.querySelector('[data-route-id="openrouter"]').textContent).toContain('OR 800/1000 left')
		expect(vm.$el.querySelector('[data-route-id="gemini"]').textContent).toContain('Gemini 4 today')

		const nvidia = vm.$el.querySelector('[data-route-id="nvidia"]')
		expect(nvidia.textContent).toContain('Nvidia unknown: no lanes for provider')
		expect(nvidia.textContent).not.toMatch(/\b0\b/)
		expect(nvidia.classList.contains('nc-tower-chip--ok')).toBe(false)
		expect(nvidia.querySelector('[data-route-cost]')).toBeNull()
	})

	it('draws a usage bar only for a fresh percent, and keeps an ok+stale reading marked stale', () => {
		const fresh = headerWith([{
			id: 'supergrok',
			label: 'SuperGrok',
			kind: 'paid',
			state: 'ok',
			used_text: '12%',
			limit_text: 'unknown',
			stale: false,
			cost_text: '$3.00 today',
		}])
		const freshVm = mount(WorkHeader, { header: fresh, freePanel: freePanelStub() })
		const freshChip = freshVm.$el.querySelector('[data-route-id="supergrok"]')
		const bar = freshChip.querySelector('.nc-tower-usage')
		expect(bar).toBeTruthy()
		expect(bar.getAttribute('aria-valuenow')).toBe('12')
		expect(freshChip.querySelector('[data-route-cost]').textContent).toBe('CLI-reported, $3.00 today')

		const staleOk = headerWith([{
			id: 'cursor',
			label: 'Cursor',
			kind: 'paid',
			state: 'ok',
			used_text: '1',
			limit_text: '5',
			stale: true,
			reason: 'reading older than its window',
		}])
		const staleVm = mount(WorkHeader, { header: staleOk, freePanel: freePanelStub() })
		const staleChip = staleVm.$el.querySelector('[data-route-id="cursor"]')
		expect(staleChip.textContent).toContain('Cursor 1/5 [stale]')
		expect(staleChip.classList.contains('nc-tower-chip--ok')).toBe(false)
		expect(staleChip.classList.contains('nc-tower-chip--warn')).toBe(true)
		expect(staleChip.querySelector('.nc-tower-usage')).toBeNull()
	})

	it('puts the same facts on one compact phone line', () => {
		const model = {
			...headerWith(sampleRoutes()),
			problemCount: 2,
			claude: { level: 'amber', fiveHour: 0.2, sevenDay: 0.92, resetText: 'Thu 4:00 AM PT', ageText: '0 min' },
		}
		const vm = mount(WorkHeader, { phone: true, header: model, freePanel: freePanelStub() })
		expect(vm.$el.tagName).toBe('P')
		expect(vm.$el.classList.contains('nc-tower-work-header--compact')).toBe(true)
		expect(vm.$el.querySelector('[data-route-strip]')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-usage')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-work-meter')).toBeNull()

		const line = vm.$el.getAttribute('data-route-line')
		expect(line).toContain('SuperGrok 3/20')
		expect(line).toContain('Cursor 40% [warn/stale]')
		expect(line).toContain('paused until Thu 3 Dec 4 AM PT')
		expect(line).toContain('OR 800/1000 left')
		expect(line).toContain('Gemini 4 today')
		expect(line).toContain('Nvidia unknown: no lanes for provider')
		expect(line).toContain('costs CLI-reported')
		expect(line).not.toMatch(/Nvidia[^·]*\b0\b/)
		expect(vm.$el.textContent).toContain(line)
		expect(vm.$el.textContent.split('paused until Thu 3 Dec 4 AM PT').length - 1).toBe(1)

		const ids = ['supergrok', 'cursor', 'claude', 'openrouter', 'gemini', 'nvidia']
		let cursor = -1
		for (const id of ids) {
			const route = sampleRoutes().find((entry) => entry.id === id)
			const word = route.label
			const at = line.indexOf(word)
			expect(at).toBeGreaterThan(cursor)
			cursor = at
		}
	})

	it('leaves the phone line without a route section when routes are absent', () => {
		const model = { ...headerWith(undefined), problemCount: 2 }
		const vm = mount(WorkHeader, { phone: true, header: model, freePanel: freePanelStub() })
		expect(vm.$el.getAttribute('data-route-line')).toBeNull()
		expect(vm.$el.textContent).not.toContain('CLI-reported')
		expect(vm.$el.textContent).not.toContain('unknown:')
		expect(vm.$el.textContent).toContain('Slots 1/3')
		expect(vm.$el.textContent).toContain('2 problems')
	})
})
