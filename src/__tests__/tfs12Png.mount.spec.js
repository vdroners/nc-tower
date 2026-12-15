import { afterEach, describe, expect, it } from 'vitest'
import Vue from 'vue'
import GradesPanel from '../components/work/GradesPanel.vue'
import { gradesModel } from '../services/workGrades.js'
import { board } from './workUsageFixtures.js'

const mounted = []

function mount(component, props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(component, { props }) }).$mount(el)
	mounted.push(vm)
	return vm
}

function sampleGrades() {
	return [
		{
			id: 'nvidia-nemotron-3.5-lightning',
			model: 'nvidia/nemotron-3.5-lightning:free',
			provider: 'openrouter',
			grade: 'B+',
			success_text: '7/9 built (78%)',
			verdict_text: '3/4 pass',
			last_error: '',
			probation: false,
			disabled: false,
			attempts: 9,
			built: 7,
			disabled_reason: '',
		},
		{
			id: 'flint-v1.0-free',
			model: 'recursive/flint-v1.0:free',
			provider: 'openrouter',
			grade: 'F',
			success_text: '0/4 built (0%)',
			verdict_text: '—',
			last_error: 'rate_limit',
			probation: true,
			disabled: true,
			attempts: 4,
			built: 0,
			disabled_reason: 'held on probation',
		},
		{
			id: 'gemini-flash',
			model: 'google/gemini-2.5-flash',
			provider: 'openrouter',
			grade: 'U',
			success_text: 'no attempts',
			verdict_text: '—',
			last_error: '',
			probation: false,
			disabled: false,
			attempts: 0,
			built: 0,
			disabled_reason: '',
		},
	]
}

describe('Lane grades PNG harness (TFS-12)', () => {
	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('renders the grades panel', () => {
		const vm = mount(GradesPanel, { model: gradesModel(board({ grades: sampleGrades() })) })
		expect(vm.$el.textContent).toContain('Lane grades')
	})

	it('shows the lane rows, grades and counts when reported', () => {
		const model = gradesModel(board({ grades: sampleGrades() }))
		expect(model.reported).toBe(true)
		const vm = mount(GradesPanel, { model })
		expect(vm.$el.querySelectorAll('[data-grade-lane]').length).toBe(3)
		expect(vm.$el.textContent).toContain('nvidia-nemotron-3.5-lightning')
		expect(vm.$el.textContent).toContain('7/9 built (78%)')
		expect(vm.$el.textContent).toContain('B+')
		expect(vm.$el.textContent).toContain('3 lanes')
	})

	it('shows probation, disabled and the last error for a held lane', () => {
		const vm = mount(GradesPanel, { model: gradesModel(board({ grades: sampleGrades() })) })
		expect(vm.$el.textContent).toContain('probation')
		expect(vm.$el.textContent).toContain('disabled')
		expect(vm.$el.textContent).toContain('rate_limit')
		expect(vm.$el.textContent).toContain('held on probation')
		expect(vm.$el.querySelector('[data-probation="true"]')).toBeTruthy()
		expect(vm.$el.querySelector('[data-disabled="true"]')).toBeTruthy()
	})

	it('shows the empty sentence and no rows when nothing is reported', () => {
		const model = gradesModel(board())
		expect(model.reported).toBe(false)
		const vm = mount(GradesPanel, { model })
		expect(vm.$el.textContent).toContain('Not reported yet')
		expect(vm.$el.querySelectorAll('[data-grade-lane]').length).toBe(0)
	})
})
