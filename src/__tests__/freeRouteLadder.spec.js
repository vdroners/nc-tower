import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, describe, expect, it } from 'vitest'
import Vue from 'vue'
import FreeRouteLadder from '../components/work/FreeRouteLadder.vue'

const here = dirname(fileURLToPath(import.meta.url))
const mounted = []

/**
 * @return {object} a fresh copy of the three-rung ladder fixture
 */
function loadFixture() {
	const text = readFileSync(join(here, 'fixtures/freeRouteLadder.json'), 'utf8')
	return JSON.parse(text)
}

/**
 * Mount the ladder the way the Work page mounts a presentational block.
 *
 * @param {object} props
 * @return {import('vue').default}
 */
function mountLadder(props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(FreeRouteLadder, { props }),
	}).$mount(el)
	mounted.push(vm)
	return vm
}

/**
 * @param {import('vue').default} vm
 * @param {string} selector
 * @return {string[]}
 */
function texts(vm, selector) {
	return [...vm.$el.querySelectorAll(selector)].map((el) => el.textContent.trim())
}

/**
 * @return {string} CSS injected for this component
 */
function injectedCss() {
	const chunks = []
	for (const node of document.querySelectorAll('style')) {
		chunks.push(node.textContent || '')
	}
	return chunks.join('\n')
}

describe('Free route cascade ladder', () => {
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

	it('renders three rungs in rank order with rank 1 at the top', () => {
		const vm = mountLadder({ ladder: loadFixture() })
		const rungs = [...vm.$el.querySelectorAll('.free-route-ladder__rung')]
		expect(rungs.map((el) => el.getAttribute('data-rank'))).toEqual(['1', '2', '3'])
		expect(rungs.map((el) => el.getAttribute('data-lane'))).toEqual(['flint', 'gemini', 'legacy'])
		const tops = rungs.map((el) => Number(el.querySelector('.free-route-ladder__rung-bar').getAttribute('y1')))
		expect(tops[0]).toBeLessThan(tops[1])
		expect(tops[1]).toBeLessThan(tops[2])
	})

	it('places the running job token on its current lane', () => {
		const vm = mountLadder({ ladder: loadFixture() })
		const token = vm.$el.querySelector('.free-route-ladder__token')
		expect(token).not.toBeNull()
		expect(token.getAttribute('data-job')).toBe('ftq-wp-u5b')
		expect(token.getAttribute('data-lane')).toBe('flint')
		expect(token.textContent).toContain('ftq-wp-u5b')
		const current = vm.$el.querySelector('.free-route-ladder__rung[data-lane="flint"]')
		expect(current.getAttribute('data-status')).toBe('open')
		expect(current.contains(token)).toBe(true)
		expect(vm.$el.querySelector('.free-route-ladder__rung[data-lane="gemini"] .free-route-ladder__token')).toBeNull()
		expect(vm.$el.querySelector('.free-route-ladder__rung[data-lane="legacy"] .free-route-ladder__token')).toBeNull()
	})

	it('labels a handoff as handed off and a wait as waited', () => {
		const vm = mountLadder({ ladder: loadFixture() })
		const handoff = vm.$el.querySelector('.free-route-ladder__arrow[data-action="handoff"]')
		const wait = vm.$el.querySelector('.free-route-ladder__arrow[data-action="wait"]')
		expect(handoff).not.toBeNull()
		expect(wait).not.toBeNull()
		expect(handoff.getAttribute('data-from')).toBe('gemini')
		expect(handoff.getAttribute('data-to')).toBe('flint')
		expect(handoff.getAttribute('data-reason')).toBe('quota')
		expect(handoff.textContent).toContain('quota')
		expect(handoff.textContent).toContain('handed off')
		expect(handoff.classList.contains('free-route-ladder__arrow--handoff')).toBe(true)
		expect(handoff.querySelector('path').getAttribute('stroke-dasharray')).toBeNull()
		expect(wait.getAttribute('data-from')).toBe('flint')
		expect(wait.getAttribute('data-to')).toBe('gemini')
		expect(wait.getAttribute('data-reason')).toBe('cooldown')
		expect(wait.textContent).toContain('cooldown')
		expect(wait.textContent).toContain('waited')
		expect(wait.classList.contains('free-route-ladder__arrow--wait')).toBe(true)
		expect(wait.querySelector('path').getAttribute('stroke-dasharray')).toBe('6 4')
	})

	it('greys disabled and timeout rungs and marks them with text', () => {
		const vm = mountLadder({ ladder: loadFixture() })
		const disabled = vm.$el.querySelector('.free-route-ladder__rung[data-lane="legacy"]')
		const timeout = vm.$el.querySelector('.free-route-ladder__rung[data-lane="gemini"]')
		const active = vm.$el.querySelector('.free-route-ladder__rung[data-lane="flint"]')
		expect(disabled.classList.contains('is-muted')).toBe(true)
		expect(disabled.textContent).toContain('disabled')
		expect(timeout.classList.contains('is-muted')).toBe(true)
		expect(timeout.textContent).toContain('timeout until 8:50 PM')
		expect(active.classList.contains('is-muted')).toBe(false)
		expect(vm.$el.textContent).not.toContain('2026-12-03T')
	})

	it('marks a timeout rung with no clock as timeout and does not invent a time', () => {
		const ladder = loadFixture()
		const gemini = ladder.rungs.find((rung) => rung.lane === 'gemini')
		delete gemini.until
		delete gemini.timeout_until
		const vm = mountLadder({ ladder })
		const timeout = vm.$el.querySelector('.free-route-ladder__rung[data-lane="gemini"]')
		expect(timeout.classList.contains('is-muted')).toBe(true)
		expect(timeout.getAttribute('data-status')).toBe('timeout')
		expect(timeout.textContent).toContain('timeout')
		expect(timeout.textContent).not.toMatch(/until/i)
		expect(timeout.textContent).not.toMatch(/\d{1,2}:\d{2}/)
		expect(texts(vm, '[data-alt="rungs"] li')).toContain('2 · gemini · gemini-2.5 · timeout')
	})

	it('reads timeout_until when until is absent', () => {
		const ladder = loadFixture()
		const gemini = ladder.rungs.find((rung) => rung.lane === 'gemini')
		delete gemini.until
		gemini.timeout_until = '2026-12-03T20:50:00-08:00'
		const vm = mountLadder({ ladder })
		const timeout = vm.$el.querySelector('.free-route-ladder__rung[data-lane="gemini"]')
		expect(timeout.classList.contains('is-muted')).toBe(true)
		expect(timeout.textContent).toContain('timeout until 8:50 PM')
		expect(timeout.textContent).not.toContain('2026-12-03T')
		expect(texts(vm, '[data-alt="rungs"] li')).toContain('2 · gemini · gemini-2.5 · timeout until 8:50 PM')
	})

	it('lists the same rungs and handoffs in the text alternative', () => {
		const vm = mountLadder({ ladder: loadFixture() })
		expect(texts(vm, '[data-alt="rungs"] li')).toEqual([
			'1 · flint · flint-v1',
			'2 · gemini · gemini-2.5 · timeout until 8:50 PM',
			'3 · legacy · legacy-mini · disabled',
		])
		expect(texts(vm, '[data-alt="handoffs"] li')).toEqual([
			'ftq-wp-u5b: gemini → flint · quota · handed off',
			'ftq-wp-u5b: flint → gemini · cooldown · waited',
		])
	})

	it('draws the ladder with no tokens or arrows when jobs is empty', () => {
		const ladder = loadFixture()
		ladder.jobs = []
		const vm = mountLadder({ ladder })
		expect(vm.$el.querySelectorAll('.free-route-ladder__rung')).toHaveLength(3)
		expect(vm.$el.querySelectorAll('.free-route-ladder__token')).toHaveLength(0)
		expect(vm.$el.querySelectorAll('.free-route-ladder__arrow')).toHaveLength(0)
		expect(vm.$el.querySelectorAll('[data-alt="rungs"] li')).toHaveLength(3)
		expect(vm.$el.querySelectorAll('[data-alt="handoffs"] li')).toHaveLength(0)
	})

	it('renders nothing and does not throw when the ladder block is missing', () => {
		for (const ladder of [null, undefined, [], 'nope', 0]) {
			expect(() => mountLadder({ ladder })).not.toThrow()
			const vm = mounted[mounted.length - 1]
			const text = vm.$el && vm.$el.textContent ? vm.$el.textContent : ''
			expect(text.trim()).toBe('')
			if (vm.$el && vm.$el.querySelector) {
				expect(vm.$el.querySelector('.free-route-ladder__rung, .free-route-ladder__token, .free-route-ladder__arrow')).toBeNull()
			}
		}
		expect(() => mountLadder({})).not.toThrow()
		const omitted = mounted[mounted.length - 1]
		const omittedText = omitted.$el && omitted.$el.textContent ? omitted.$el.textContent : ''
		expect(omittedText.trim()).toBe('')
	})

	it('keeps the text alternative outside the phone drawing pane', () => {
		const vm = mountLadder({ ladder: loadFixture() })
		const drawing = vm.$el.querySelector('[data-drawing]')
		const alt = vm.$el.querySelector('.free-route-ladder__alt')
		expect(drawing).not.toBeNull()
		expect(alt).not.toBeNull()
		expect(drawing.contains(alt)).toBe(false)
		expect(vm.$el.querySelector('svg')).not.toBeNull()
		const css = injectedCss()
		expect(css).toMatch(/\.free-route-ladder__drawing\s*\{[^}]*overflow-y:\s*auto/)
		expect(css).toMatch(/\.free-route-ladder__drawing\s*\{[^}]*max-height:\s*28rem/)
		expect(css).toMatch(/max-width:\s*599px/)
		expect(css).toMatch(/max-height:\s*16rem/)
		const style = getComputedStyle(drawing)
		expect(style.overflowY).toBe('auto')
		expect(style.maxHeight).not.toBe('none')
	})

	it('draws with SVG and does not pull in a chart or graph library', () => {
		const source = readFileSync(join(here, '../components/work/FreeRouteLadder.vue'), 'utf8')
		expect(source).not.toMatch(/\b(d3|mermaid|chart\.js|konva|cytoscape|vis-network|sigma|roughjs|apexcharts|echarts)\b/i)
		expect(source).not.toMatch(/\bv-html\b/)
		expect(source).not.toMatch(/#[0-9a-fA-F]{3,8}\b/)
		const vm = mountLadder({ ladder: loadFixture() })
		const svg = vm.$el.querySelector('svg')
		expect(svg).not.toBeNull()
		expect(vm.$el.querySelector('canvas')).toBeNull()
		expect(document.title).not.toMatch(/Cascade ladder/)
		const label = document.getElementById(svg.getAttribute('aria-labelledby'))
		expect(label).not.toBeNull()
		expect(svg.contains(label)).toBe(true)
	})

	it('shows a hostile reason as text and skips arrows whose lanes are absent', () => {
		const ladder = loadFixture()
		ladder.jobs[0].handoffs[0].reason = '<img src=x onerror=alert(1)>'
		ladder.jobs[0].handoffs.push({ from: 'flint', to: 'absent', action: 'handoff', reason: 'gone' })
		ladder.jobs[0].handoffs.push(null)
		const vm = mountLadder({ ladder })
		expect(vm.$el.querySelector('img')).toBeNull()
		expect(vm.$el.textContent).toContain('<img src=x onerror=alert(1)>')
		expect(vm.$el.querySelectorAll('.free-route-ladder__arrow')).toHaveLength(2)
		expect(texts(vm, '[data-alt="handoffs"] li')).toContain('ftq-wp-u5b: flint → absent · gone · handed off')
	})
})
