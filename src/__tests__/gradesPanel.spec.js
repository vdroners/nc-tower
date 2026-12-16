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

function queryIn(vm, selector) {
	if (vm.$el && typeof vm.$el.querySelector === 'function') {
		return vm.$el.querySelector(selector)
	}
	return document.body.querySelector(selector)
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

describe('Lane grades (TFS-12)', () => {
	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('mounts three grade rows from board.grades without recomputing them', () => {
		const model = gradesModel(board({ grades: sampleGrades() }))
		expect(model.reported).toBe(true)
		const vm = mount(GradesPanel, { model })
		const rows = vm.$el.querySelectorAll('[data-grade-lane]')
		expect(rows.length).toBe(3)
		expect(document.body.textContent).toContain('nvidia-nemotron-3.5-lightning')
		expect(document.body.textContent).toContain('7/9 built (78%)')
		expect(document.body.textContent).toContain('B+')
		expect(document.body.textContent).toContain('rate_limit')
		expect(document.body.textContent).toContain('held on probation')
		expect(queryIn(vm, '[data-probation="true"]')).toBeTruthy()
		expect(queryIn(vm, '[data-disabled="true"]')).toBeTruthy()
	})

	it('shows the empty sentence when the grades block is absent', () => {
		const model = gradesModel(board())
		expect(model.reported).toBe(false)
		const vm = mount(GradesPanel, { model })
		expect(queryIn(vm, '[data-grades-empty]').textContent).toBe('Not reported yet')
		expect(queryIn(vm, '[data-grades-empty]').textContent).not.toMatch(/0/)
		expect(vm.$el.querySelectorAll('[data-grade-lane]').length).toBe(0)
	})

	it('treats a non-array grades block as unreported', () => {
		const model = gradesModel(board({ grades: { id: 'nope' } }))
		expect(model.reported).toBe(false)
		expect(model.rows).toEqual([])
		const vm = mount(GradesPanel, { model })
		expect(queryIn(vm, '[data-grades-empty]').textContent).toBe('Not reported yet')
	})

	it('renders an empty list as "Not reported yet", never a zero count', () => {
		const model = gradesModel(board({ grades: [] }))
		expect(model.reported).toBe(false)
		expect(model.summary).toBe('Not reported yet')
		const vm = mount(GradesPanel, { model })
		expect(queryIn(vm, '[data-grades-empty]').textContent).toBe('Not reported yet')
	})

	it('renders no grade-edit control in the grades list', () => {
		const model = gradesModel(board({ grades: sampleGrades() }))
		const vm = mount(GradesPanel, { model })
		const list = queryIn(vm, '[data-grades]')
		expect(list).toBeTruthy()
		expect(list.querySelectorAll('button, input, select, textarea').length).toBe(0)
	})

	it('says "no reading" instead of inventing counts (TFS-12 fix r1)', () => {
		const rows = [
			{ id: 'bad-clock', grade: 'U', success_text: 'unknown (bad clock)', attempts: 0, built: 0 },
			{ id: 'no-built', grade: 'C', success_text: '', attempts: 5 },
			{ id: 'has-both', grade: 'B', success_text: '', attempts: 5, built: 3 },
		]
		const vm = mount(GradesPanel, { model: gradesModel({ grades: rows }) })
		const text = (id) => queryIn(vm, `[data-grade-lane="${id}"] [data-grade-counts]`)
		expect(text('bad-clock').textContent.trim()).toBe('no reading')
		expect(text('no-built').textContent.trim()).toBe('no reading')
		expect(text('has-both').textContent.trim()).toBe('3/5 built')
		expect(document.body.textContent).not.toContain('0/0')
		expect(document.body.textContent).not.toContain('5/5')
	})

	it('does not repeat counts when success_text already carries them', () => {
		const vm = mount(GradesPanel, { model: gradesModel({ grades: sampleGrades() }) })
		expect(queryIn(vm, '[data-grade-counts]')).toBeNull()
		expect(document.body.textContent.match(/7\/9 built/g)).toHaveLength(1)
	})
})
