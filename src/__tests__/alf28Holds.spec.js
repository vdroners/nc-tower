import { afterEach, describe, expect, it } from 'vitest'
import Vue from 'vue'
import HeldMergeBatches from '../components/work/HeldMergeBatches.vue'
import { heldBatchesModel } from '../services/workHolds.js'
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

function sampleHeldBatches() {
	return {
		batches: [
			{
				id: 'a08in',
				label: 'a08in',
				ready: false,
				ready_n: 1,
				total_n: 2,
				progress_text: '1 of 104 ready',
				repos: ['vdroners/nc-gcs', 'vdroners/nc-tower'],
				jobs: [
					{
						id: 'a08in-a',
						gate_verdict: 'pass',
						repo: 'vdroners/nc-gcs',
						branch: 'claw/a08in-a',
						title: 'First',
					},
					{
						id: 'a08in-b',
						gate_verdict: 'fix_needed',
						repo: 'vdroners/nc-tower',
						branch: 'claw/a08in-b',
					},
				],
			},
			{
				id: 'wb',
				label: 'wb',
				ready: true,
				ready_n: 1,
				total_n: 1,
				progress_text: '1 ready',
				repos: ['vdroners/nc-tower'],
				jobs: [{ id: 'wb-fix7', gate_verdict: 'pass', repo: 'vdroners/nc-tower' }],
			},
		],
		ungrouped: [{ id: 'solo-hold', gate_verdict: 'pass' }],
		as_of: '2026-12-01T16:00:00-08:00',
	}
}

describe('ALF-28 held merge batches (TU-holds-ui)', () => {
	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('hides the section when board.held_batches is absent', () => {
		const model = heldBatchesModel(board())
		expect(model.show).toBe(false)
		mount(HeldMergeBatches, { model })
		expect(document.body.querySelector('[data-held-batches]')).toBeNull()
		expect(document.body.querySelector('#work-held-merge')).toBeNull()
	})

	it('renders chain batches, progress, ready badge, and gate chips', () => {
		const model = heldBatchesModel(board({ held_batches: sampleHeldBatches() }))
		expect(model.show).toBe(true)
		expect(model.summary).toContain('2 batch')
		const vm = mount(HeldMergeBatches, { model })
		const root = queryIn(vm, '#work-held-merge') || queryIn(vm, '[data-held-batches]')
		expect(root).toBeTruthy()
		expect(document.body.textContent).toContain('Ready to merge (held)')
		expect(document.body.textContent).toContain('1 of 104 ready')
		const a08 = queryIn(vm, '[data-held-batch="a08in"]')
		expect(a08).toBeTruthy()
		expect(a08.querySelector('[data-gate-verdict="fix_needed"]').className).toContain('nc-tower-chip--warn')
		expect(queryIn(vm, '[data-held-batch="wb"] [data-held-ready]')).toBeTruthy()
		expect(queryIn(vm, '[data-held-as-of]').textContent).toContain('2026-12-01')
	})

	it('lists ungrouped hold_ready jobs', () => {
		const model = heldBatchesModel(board({ held_batches: sampleHeldBatches() }))
		const vm = mount(HeldMergeBatches, { model })
		const solo = queryIn(vm, '[data-held-ungrouped-job]')
		expect(solo).toBeTruthy()
		expect(solo.textContent).toContain('solo-hold')
	})

	it('defaults severity to warn when a batch is not ready', () => {
		const model = heldBatchesModel(board({ held_batches: sampleHeldBatches() }))
		expect(model.severity).toBe('warn')
		expect(model.defaultOpen).toBe(true)
	})
})