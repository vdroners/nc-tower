import { afterEach, describe, expect, it } from 'vitest'
import Vue from 'vue'
import SliceDetail from '../components/work/SliceDetail.vue'

const mounted = []
function mount(slice, extra = {}) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(SliceDetail, { props: { slice, ...extra } }) }).$mount(el)
	mounted.push(vm)
	return vm
}

function review() {
	return {
		id: 'nc-tower-tfs-18', column: 'review', round: 2,
		step: { name: 'review', round: 2 },
		steps: [
			{ name: 'build', round: 1 },
			{ name: 'review', round: 1 },
			{ name: 'review', round: 2 },
		],
		failed_rounds: [1],
		chain: { upstream: ['nc-tower-tfs-16'], downstream: ['nc-tower-tfs-19'] },
	}
}

afterEach(() => {
	for (const vm of mounted) vm.$destroy()
	mounted.length = 0
	document.body.replaceChildren()
})

describe('SliceDetail', () => {
	it('mounts round 2 as current and failed round 1 as text', () => {
		const vm = mount(review())
		const steps = vm.$el.querySelectorAll('.nc-tower-slice-detail__steps li')
		expect(steps).toHaveLength(3)
		expect(vm.$el.querySelector('[data-failed-rounds]').textContent).toContain('Round 1 failed')
		expect(vm.$el.querySelectorAll('[data-failed="true"]')).toHaveLength(0)
		expect(steps[2].textContent).toContain('Round 2')
		expect(steps[2].textContent).toContain('current')
		expect(steps[2].getAttribute('data-current')).toBe('true')
	})

	it('mounts upstream and downstream names as text lists', () => {
		const vm = mount(review())
		expect(vm.$el.querySelector('.nc-tower-slice-detail__upstream').textContent).toContain('nc-tower-tfs-16')
		expect(vm.$el.querySelector('.nc-tower-slice-detail__downstream').textContent).toContain('nc-tower-tfs-19')
		expect(vm.$el.querySelector('svg, canvas')).toBeNull()
	})

	it('shows an incomplete land checklist with no Grant or Land button', () => {
		const slice = { ...review(), column: 'merging', land: {
			review: 'passed', cross_family: 'passed', grant: 'missing', requires: 'Sarge grant',
		} }
		const vm = mount(slice)
		expect(vm.$el.querySelector('[data-check="review"]').textContent).toContain('passed')
		expect(vm.$el.querySelector('[data-check="cross-family"]').textContent).toContain('passed')
		expect(vm.$el.querySelector('[data-check="grant"]').textContent).toContain('missing')
		expect(vm.$el.querySelector('[data-check="missing"]').textContent).toContain('Sarge grant')
		const buttons = [...vm.$el.querySelectorAll('button')]
		expect(buttons.map((button) => button.textContent.trim())).not.toContain('Grant')
		expect(buttons.map((button) => button.textContent.trim())).not.toContain('Land')
		expect(buttons).toHaveLength(0)
	})

	it('renders job strings as text and reports absent details honestly', () => {
		const markup = '<img id="detail-markup" src="x">'
		const slice = { ...review(), upstream: [markup] }
		const vm = mount(slice)
		expect(vm.$el.querySelector('#detail-markup')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-slice-detail__upstream').textContent).toContain(markup)
		expect(mount({}).$el.textContent).toContain('no reading')
	})

	it('shows the snapshot age and labels an old snapshot stale', () => {
		const now = Date.parse('2026-12-15T12:00:00Z')
		const fresh = mount(review(), { readAt: '2026-12-15T11:58:00Z', nowMs: now })
		const freshLine = fresh.$el.querySelector('.nc-tower-slice-detail__snapshot')
		expect(freshLine.getAttribute('data-stale')).toBe('false')
		expect(freshLine.textContent).toContain('2m old')
		const old = mount(review(), { readAt: '2026-12-15T10:00:00Z', nowMs: now })
		const oldLine = old.$el.querySelector('.nc-tower-slice-detail__snapshot')
		expect(oldLine.getAttribute('data-stale')).toBe('true')
		expect(oldLine.textContent).toContain('snapshot stale')
		expect(oldLine.textContent).toContain('2h old')
		expect(mount(review()).$el.querySelector('.nc-tower-slice-detail__snapshot').textContent).toContain('no reading')
	})

	it('says no steps for an empty list and no reading for unparsable missing items', () => {
		const empty = mount({ id: 'x', steps: [] })
		expect(empty.$el.textContent).toContain('no steps')
		const bad = mount({ id: 'x', missing_items: { foo: 1 } })
		expect(bad.$el.querySelector('[data-check="missing"]').textContent).toContain('no reading')
		const none = mount({ id: 'x', missing_items: [] })
		expect(none.$el.querySelector('[data-check="missing"]').textContent).toContain('none')
	})
})
