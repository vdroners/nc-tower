import { afterEach, describe, expect, it } from 'vitest'
import Vue from 'vue'
import RunningNow from '../components/work/RunningNow.vue'

const mounted = []

function mount(board) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(RunningNow, { props: { board } }) }).$mount(el)
	mounted.push(vm)
	return vm.$el
}

afterEach(() => {
	while (mounted.length) {
		const vm = mounted.pop()
		vm.$destroy()
		vm.$el.remove()
	}
})

function item(over) {
	return {
		id: 'job-1', title: 'A job', stage: 'building', builder: 'cc', builder_label: 'Claude',
		model: 'claude-sonnet-5-5', account: 'claude p2', profile: 'p2', elapsed_s: 600, last_activity_s: 20,
		attempts: [{ kind: 'build', status: null, run_id: 'r-1' }], ...over,
	}
}

function states(el) {
	return [...el.querySelectorAll('.nc-tower-running__step')].map((s) => s.dataset.state)
}

describe('Running now', () => {
	it('lights Build for a build', () => {
		const el = mount({ items: [item()] })
		expect(states(el)).toEqual(['current', 'todo', 'todo', 'todo'])
		expect(el.querySelector('.nc-tower-running__elapsed').textContent).toBe('10 min')
	})

	it('lights Review and names the reviewer family', () => {
		const el = mount({ items: [item({ stage: 'gate', builder: 'cursor', builder_label: 'Cursor', account: 'cursor', profile: null })] })
		expect(states(el)).toEqual(['done', 'current', 'todo', 'todo'])
		expect(el.querySelector('.nc-tower-running__reviewer').textContent).toContain('reviewing: Cursor')
	})

	it('lights Merge test', () => {
		const el = mount({ items: [item({ stage: 'merge_test' })] })
		expect(states(el)).toEqual(['done', 'done', 'current', 'todo'])
	})

	it('shows a stalled item amber with minutes of silence, in its own step', () => {
		const el = mount({ items: [item({
			stage: 'stalled', last_activity_s: 1260,
			attempts: [{ kind: 'build', run_id: 'x-rev-wp-1' }],
		})] })
		expect(states(el)).toEqual(['done', 'stalled', 'todo', 'todo'])
		expect(el.querySelector('.nc-tower-running__card--stalled')).not.toBeNull()
		expect(el.querySelector('.nc-tower-running__stall').textContent).toBe('no output for 21 min')
	})

	it('treats a long-silent building item as stalled and does not invent minutes when unknown', () => {
		const el = mount({ items: [item({ last_activity_s: 3000 }), item({ id: 'j2', stage: 'stalled', last_activity_s: null })] })
		const texts = [...el.querySelectorAll('.nc-tower-running__stall')].map((n) => n.textContent)
		expect(texts).toContain('no output for 50 min')
		expect(texts).toContain('stalled, no recent output')
	})

	it('shows the right chip for each account', () => {
		const cases = [
			[{ account: 'free lane', builder: 'openclaw', profile: null, model: 'nvidia-trial/z-ai/glm-5.3-flash' }, 'free', 'Free lane'],
			[{ account: 'claude p1', profile: 'p1' }, 'p1', 'Claude p1'],
			[{ account: 'claude p2', profile: 'p2' }, 'p2', 'Claude p2'],
			[{ account: 'codex', builder: 'codex', profile: null }, 'codex', 'Codex'],
			[{ account: 'cursor', builder: 'cursor', profile: null }, 'cursor', 'Cursor'],
		]
		for (const [over, kind, label] of cases) {
			const el = mount({ items: [item(over)] })
			const chip = el.querySelector('.nc-tower-running__lane')
			expect(chip.dataset.lane).toBe(kind)
			expect(chip.textContent).toBe(label)
		}
		const free = mount({ items: [item(cases[0][0])] })
		expect(free.querySelector('.nc-tower-running__model').textContent).toBe('glm-5.3-flash')
		expect(free.querySelector('.nc-tower-running__model').title).toBe('nvidia-trial/z-ai/glm-5.3-flash')
	})

	it('shows attempt text only when there was an earlier attempt', () => {
		const one = mount({ items: [item()] })
		expect(one.querySelector('.nc-tower-running__attempt')).toBeNull()
		const two = mount({ items: [item({ attempts: [{ kind: 'build', reason: 'rate_limit' }, { kind: 'build' }] })] })
		expect(two.querySelector('.nc-tower-running__attempt').textContent).toContain('attempt 2 · after rate limit')
		const up = mount({ items: [item({ ladder_step: 'step-up', attempts: [{ kind: 'build' }, { kind: 'build' }] })] })
		expect(up.querySelector('.nc-tower-running__attempt').textContent).toContain('step-up')
	})

	it('shows the empty state with the next queued job', () => {
		const el = mount({ items: [item({ stage: 'queued' }), item({ id: 'm', stage: 'merged' })], queues: [{ id: 'queue', rows: [
			{ id: 'a', title: 'Started one', state: 'STARTED' }, { id: 'wp-d5', title: 'WP D5 job', state: 'queued' },
		] }] })
		expect(el.querySelector('.nc-tower-running__card')).toBeNull()
		expect(el.querySelector('.nc-tower-running__empty').textContent.replace(/\s+/g, ' ').trim()).toBe('Idle. Next: WP D5 job')
	})

	it('shows an empty state with no board or no queue', () => {
		expect(mount(null).querySelector('.nc-tower-running__empty').textContent).toContain('Nothing queued')
		expect(mount({}).querySelector('.nc-tower-running__empty')).not.toBeNull()
	})

	it('truncates a long title and keeps the full text in the tooltip', () => {
		const long = 'x'.repeat(200)
		const el = mount({ items: [item({ title: long })] })
		const h = el.querySelector('.nc-tower-running__title')
		expect(h.textContent.length).toBeLessThan(80)
		expect(h.textContent.endsWith('…')).toBe(true)
		expect(h.title).toBe(long)
	})

	it('renders board strings as text, never HTML', () => {
		const el = mount({ items: [item({ title: '<img src=x onerror=1>' })] })
		expect(el.querySelector('img')).toBeNull()
		expect(el.querySelector('.nc-tower-running__title').textContent).toBe('<img src=x onerror=1>')
	})

	it('hides absent optional parts without throwing', () => {
		const el = mount({ items: [{ id: 'bare', stage: 'building' }] })
		expect(el.querySelector('.nc-tower-running__model')).toBeNull()
		expect(el.querySelector('.nc-tower-running__lane')).toBeNull()
		expect(el.querySelector('.nc-tower-running__elapsed')).toBeNull()
	})
})
