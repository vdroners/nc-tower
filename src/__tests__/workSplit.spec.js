import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkHeader from '../components/work/WorkHeader.vue'
import FreeLanesPanel from '../components/work/FreeLanesPanel.vue'
import { board } from './workUsageFixtures.js'
import { headerInfo } from '../services/workboard.js'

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
	it('mounts the desktop header from an existing fixture-derived view model', () => {
		const model = headerInfo(board(), Date.now())
		const wrapper = mount(WorkHeader, { propsData: { header: model, freePanel: freePanel({ show: false }) } })
		expect(wrapper.element.tagName).toBe('DIV')
		expect(wrapper.classes()).toContain('nc-tower-work-level--none')
		expect(wrapper.attributes('data-level')).toBeUndefined()
		expect(wrapper.text()).toContain('Slots 1/3')
		expect(wrapper.text()).toContain('resets —')
		expect(wrapper.findAll('.nc-tower-work-meter')).toHaveLength(2)
	})

	it('mounts the compact header with the free-lane summary and no meters', () => {
		const model = { ...headerInfo(board(), Date.now()), problemCount: 2, claude: { level: 'amber', fiveHour: 0.2, sevenDay: 0.92, resetText: 'Thu 4:00 AM PT', ageText: '0 min' } }
		const wrapper = mount(WorkHeader, { propsData: { phone: true, header: model, freePanel: freePanel() } })
		expect(wrapper.element.tagName).toBe('P')
		expect(wrapper.classes()).toContain('nc-tower-work-header--compact')
		expect(wrapper.text()).toBe('Slots 1/3 · Claude wk 92% · 2 problems · Free 1/2 busy · OR 8/10')
		expect(wrapper.find('.nc-tower-work-meter').exists()).toBe(false)
	})

	it('mounts free-lane details and forwards the section refresh', async () => {
		const wrapper = mount(FreeLanesPanel, { propsData: { freePanel: freePanel() } })
		expect(wrapper.find('.nc-tower-section__title').text()).toBe('Free lanes')
		expect(wrapper.find('[data-badge="trial"]').text()).toBe('trial')
		expect(wrapper.text()).toContain('esc-1 · paid_wait')
		expect(wrapper.text()).toContain('hold-1 · hold_ready')
		expect(wrapper.text()).toContain('quiet overnight')
		await wrapper.find('.nc-tower-section__head button:last-child').trigger('click')
		expect(wrapper.emitted('refresh')).toHaveLength(1)
	})

	it('does not mount a section when the free-lane view model hides it', () => {
		const wrapper = mount(FreeLanesPanel, { propsData: { freePanel: freePanel({ show: false }) } })
		expect(wrapper.find('#work-free-lanes').exists()).toBe(false)
	})
})
