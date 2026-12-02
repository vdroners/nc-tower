import { afterEach, describe, expect, it } from 'vitest'
import Vue from 'vue'
import WorkHeader from '../components/work/WorkHeader.vue'
import FreeLanesPanel from '../components/work/FreeLanesPanel.vue'
import { board } from './workUsageFixtures.js'
import { headerInfo } from '../services/workboard.js'

const mounted = []

/** Mount a component with the project's existing Vue 2 test convention. */
function mount(component, props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(component, { props }) }).$mount(el)
	mounted.push(vm)
	return vm
}

function freePanel(overrides = {}) {
	const fixture = board({
		freetier: {
			lanes: [{ id: 'flint', model: 'flint-v1', trial: true, status: 'idle', job: 'job-1', built: 4 }],
			catalog: { new: ['a', 'b'], dead: ['gone'], disabled: [], proposed: ['p1', 'p2', 'p3'], age_s: 45 },
			escalations: [{ id: 'esc-1', state: 'paid_wait' }],
			holds: [{ id: 'hold-1', state: 'hold_ready' }],
			digest: 'quiet overnight',
		},
	})
	return {
		show: true,
		freeLine: 'Free 1/2 busy · OR 8/10',
		orText: 'OR 8/10',
		summary: 'Free 1/2 busy · OR 8/10',
		cooldownLabel: '',
		lanes: fixture.freetier.lanes.map((lane) => ({ ...lane, key: lane.id, badge: 'trial', statusClass: '', counts: '4 built' })),
		catalog: { newCount: 2, deadCount: 1, disabledCount: 0, proposedCount: 3, age: '45s' },
		escalations: fixture.freetier.escalations,
		holds: fixture.freetier.holds,
		digest: fixture.freetier.digest,
		severity: 'warn',
		defaultOpen: true,
		...overrides,
	}
}

describe('Work split components', () => {
	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
		localStorage.clear()
	})

	it('mounts the desktop header from an existing fixture-derived view model', () => {
		const model = headerInfo(board(), Date.now())
		const vm = mount(WorkHeader, { header: model, freePanel: freePanel({ show: false }) })
		expect(vm.$el.tagName).toBe('DIV')
		expect(vm.$el.classList.contains('nc-tower-work-level--none')).toBe(true)
		expect(vm.$el.hasAttribute('data-level')).toBe(false)
		expect(vm.$el.textContent).toContain('Slots 1/3')
		expect(vm.$el.textContent).toContain('resets —')
		expect(vm.$el.querySelectorAll('.nc-tower-work-meter')).toHaveLength(2)
	})

	it('mounts the compact header with the free-lane summary and no meters', () => {
		const model = { ...headerInfo(board(), Date.now()), problemCount: 2, claude: { level: 'amber', fiveHour: 0.2, sevenDay: 0.92, resetText: 'Thu 4:00 AM PT', ageText: '0 min' } }
		const vm = mount(WorkHeader, { phone: true, header: model, freePanel: freePanel() })
		expect(vm.$el.tagName).toBe('P')
		expect(vm.$el.classList.contains('nc-tower-work-header--compact')).toBe(true)
		expect(vm.$el.textContent).toBe('Slots 1/3 · Claude wk 92% · 2 problems · Free 1/2 busy · OR 8/10')
		expect(vm.$el.querySelector('.nc-tower-work-meter')).toBeNull()
	})

	it('mounts free-lane details and forwards the section refresh', async () => {
		const vm = mount(FreeLanesPanel, { freePanel: freePanel() })
		expect(vm.$el.querySelector('.nc-tower-section__title').textContent).toBe('Free lanes')
		expect(vm.$el.querySelector('[data-badge="trial"]').textContent).toBe('trial')
		expect(vm.$el.textContent).toContain('esc-1 · paid_wait')
		expect(vm.$el.textContent).toContain('hold-1 · hold_ready')
		expect(vm.$el.textContent).toContain('quiet overnight')
		const panel = vm.$children[0]
		panel.$on('refresh', () => { vm.refreshed = true })
		vm.$el.querySelector('.nc-tower-section__head button:last-child').click()
		await Vue.nextTick()
		expect(vm.refreshed).toBe(true)
	})

	it('does not mount a section when the free-lane view model hides it', () => {
		const vm = mount(FreeLanesPanel, { freePanel: freePanel({ show: false }) })
		expect(document.querySelector('#work-free-lanes')).toBeNull()
	})
})
