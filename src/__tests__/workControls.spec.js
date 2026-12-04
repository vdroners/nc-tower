import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import axios from '@nextcloud/axios'
import Vue from 'vue'
import { fetchBoard } from '../services/workboard.js'
import Work from '../views/Work.vue'

vi.mock('@nextcloud/axios', () => ({
	default: {
		post: vi.fn(),
		get: vi.fn(),
	},
}))

vi.mock('@nextcloud/router', () => ({
	generateUrl: (url) => url,
}))

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return {
		...actual,
		fetchBoard: vi.fn(),
	}
})

const UUID = '11111111-1111-4111-8111-111111111111'
const mounted = []

/**
 * @param {number} px
 */
function setWidth(px) {
	Object.defineProperty(window, 'innerWidth', {
		configurable: true,
		writable: true,
		value: px,
	})
}

/**
 * @param {object} [extra]
 * @return {object}
 */
function board(extra = {}) {
	return {
		schema: 1,
		generated_at: new Date().toISOString(),
		slots: { used: 1, max: 3 },
		claude: { five_hour: 0.2, seven_day: 0.4, resets: {}, age_s: 5 },
		queues: [{
			id: 'fu-queue',
			state: 'running',
			paused: false,
			runner_alive: true,
			current: 'FU-4',
			remaining: 8,
		}],
		needs_sarge: [{
			id: 't2078s13681',
			type: 'ask',
			question: 'Rerun FU-1 or hold?',
			options: ['rerun', 'hold'],
			rec: 'rerun',
			asked_at: '1:20 PM PT',
		}],
		items: [
			{
				id: 'signed-amend',
				title: 'Let a signed preflight be amended',
				stage: 'building',
				builder: 'grok',
				builder_label: 'SuperGrok',
				model: 'grok-4.7',
				percent: 33,
				percent_kind: 'verified',
				elapsed_s: 1620,
				now: 'Editing the checklist',
			},
			{
				id: 'ncsim',
				title: 'NC Sim multi-vehicle infra',
				stage: 'building',
				builder: 'cursor',
				builder_label: 'Cursor',
				model: 'grok-composer',
				percent: 50,
				percent_kind: 'est',
				elapsed_s: 120,
			},
			{
				id: 'doubled-name',
				title: 'Fix the doubled name on card 166',
				stage: 'failed',
				builder: 'openclaw',
				builder_label: 'OpenClaw',
				model: 'glm-4.7-flash',
				problem: 'rate limits',
				percent: 0,
				percent_kind: 'est',
			},
			{
				id: 'sec-row',
				title: 'Security review',
				stage: 'queued',
				type: 'security',
				builder: 'grok',
				builder_label: 'SuperGrok',
				queue: '1',
			},
			{
				id: 'plain-row',
				title: 'Plain queued row',
				stage: 'held',
				builder: 'cursor',
				builder_label: 'Cursor',
				queue: '2',
			},
			{
				id: 'ship',
				title: 'Ship the tower',
				stage: 'merged',
				version: '5.0.97',
				builder: 'grok',
				builder_label: 'SuperGrok',
				ended_at: new Date().toISOString(),
				percent: 100,
				percent_kind: 'verified',
			},
		],
		usage: {
			grok: 'SuperGrok today $2.10',
			cursor: 'Cursor tokens 191k',
			openclaw: 'OpenClaw 3 of 8 ok',
		},
		...extra,
	}
}

/**
 * @param {object} root
 * @param {string} name
 * @return {object|null}
 */
function findNamed(root, name) {
	if (root.$options && root.$options.name === name) {
		return root
	}
	for (const child of root.$children || []) {
		const found = findNamed(child, name)
		if (found) {
			return found
		}
	}
	return null
}

/**
 * @return {Promise<object>}
 */
async function mount() {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(Work),
	}).$mount(el)
	mounted.push(vm)
	await vi.waitFor(() => {
		const work = findNamed(vm, 'Work')
		if (!work || work.loading) {
			throw new Error('still loading')
		}
	})
	return vm
}

/**
 * @param {Element} root
 * @param {string} title
 * @return {Element}
 */
function card(root, title) {
	const found = [...root.querySelectorAll('.nc-tower-work-card')].find((el) => el.textContent.includes(title))
	expect(found).toBeTruthy()
	return found
}

/**
 * @param {Element} root
 * @return {Element}
 */
function dialog(root) {
	const found = root.querySelector('.nc-tower-work-dialog')
	expect(found).toBeTruthy()
	return found
}

/**
 * @param {Element} el
 * @param {string} value
 */
async function typeInto(el, value) {
	el.value = value
	el.dispatchEvent(new Event('input', { bubbles: true }))
	await Vue.nextTick()
}

/**
 * @param {Element} el
 * @param {string} value
 */
async function choose(el, value) {
	el.value = value
	el.dispatchEvent(new Event('change', { bubbles: true }))
	await Vue.nextTick()
}

describe('Work controls', () => {
	beforeEach(() => {
		localStorage.clear()
		setWidth(1200)
		fetchBoard.mockReset()
		fetchBoard.mockResolvedValue(board())
		axios.post.mockReset()
		axios.get.mockReset()
		axios.post.mockResolvedValue({ data: { ok: true, uuid: UUID, state: 'pending' } })
		axios.get.mockResolvedValue({
			data: { ok: true, state: 'done', uuid: UUID, result: { by: 'sarge', via: 'board' } },
		})
	})

	afterEach(() => {
		vi.useRealTimers()
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) {
				vm.$el.remove()
			}
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('pauses after the current job and does not offer resume while the runner is up', async () => {
		const vm = await mount()
		expect(vm.$el.textContent).toContain('Runner running')
		expect(vm.$el.querySelector('[data-verb="fu_queue_resume"]')).toBeNull()
		vm.$el.querySelector('[data-verb="fu_queue_pause"]').click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		expect(box.textContent).toContain('Pause after FU-4 finishes? Nothing running is stopped.')
		box.querySelector('.nc-tower-work-confirm').click()
		await vi.waitFor(() => {
			expect(vm.$el.textContent).toContain('requested -> done')
		})
		const body = axios.post.mock.calls[0][1]
		expect(body.verb).toBe('fu_queue_pause')
		expect(body.args).toEqual({ queue: 'fu-queue' })
	})

	it('says a paused queue with no live runner starts a new runner', async () => {
		fetchBoard.mockResolvedValue(board({
			queues: [{
				id: 'fu-queue',
				state: 'paused',
				paused: true,
				runner_alive: false,
				waiting: 8,
				first: 'A3',
				remaining: 8,
			}],
		}))
		const vm = await mount()
		expect(vm.$el.querySelector('.nc-tower-work-runner')).toBeNull()
		const button = vm.$el.querySelector('[data-verb="fu_queue_resume"]')
		expect(button.textContent).toBe('Start runner')
		expect(button.textContent.toLowerCase()).not.toContain('resume')
		button.click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		expect(box.textContent).toContain('Starts a new runner for 8 waiting rows (A3 first)')
		expect(box.textContent.toLowerCase()).not.toContain('resume')
	})

	it('uses the same new-runner wording when there is no runner', async () => {
		fetchBoard.mockResolvedValue(board({
			queues: [{
				id: 'fu-queue',
				state: 'no runner',
				paused: false,
				runner_alive: false,
				waiting: 3,
				first: 'B1',
			}],
		}))
		const vm = await mount()
		vm.$el.querySelector('[data-verb="fu_queue_resume"]').click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		expect(box.textContent).toContain('Starts a new runner for 3 waiting rows (B1 first)')
		expect(box.textContent.toLowerCase()).not.toContain('resume')
	})

	it('keeps the approve button disabled until the typed text matches', async () => {
		const vm = await mount()
		card(vm.$el, 'Ship the tower').querySelector('[data-verb="approve_deploy"]').click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		expect(box.textContent).toContain('The server refuses if anything is armed or airborne.')
		expect(box.textContent).toContain('Alfred still runs the deploy.')
		const button = box.querySelector('.nc-tower-work-confirm')
		const input = box.querySelector('.nc-tower-work-deploy')
		expect(button.disabled).toBe(true)
		await typeInto(input, 'DEPLOY 5.0.9')
		expect(button.disabled).toBe(true)
		await typeInto(input, 'deploy 5.0.97')
		expect(button.disabled).toBe(true)
		await typeInto(input, 'DEPLOY 5.0.97 ')
		expect(button.disabled).toBe(true)
		await typeInto(input, 'DEPLOY 5.0.97')
		expect(button.disabled).toBe(false)
		button.click()
		await vi.waitFor(() => expect(axios.post).toHaveBeenCalled())
		expect(axios.post.mock.calls[0][1].confirm_text).toBe('DEPLOY 5.0.97')
		expect(axios.post.mock.calls[0][1].args).toEqual({ item: 'ship', version: '5.0.97' })
	})

	it('requires a reason before stop, and a phone hold of 5 seconds', async () => {
		const vm = await mount()
		card(vm.$el, 'Let a signed preflight be amended').querySelector('[data-verb="stop_job"]').click()
		await Vue.nextTick()
		let box = dialog(vm.$el)
		expect(box.textContent).toContain('Let a signed preflight be amended')
		expect(box.textContent).toContain('SuperGrok · grok-4.7')
		expect(box.textContent).toContain('27 min')
		expect(box.textContent).toContain('Verified progress: 33%')
		expect(box.textContent).toContain('uncommitted work may be lost')
		const confirm = box.querySelector('.nc-tower-work-confirm')
		expect(confirm.disabled).toBe(true)
		await typeInto(box.querySelector('.nc-tower-work-reason'), 'stuck on the checklist')
		expect(confirm.disabled).toBe(false)
		box.querySelector('.nc-tower-work-cancel').click()
		await Vue.nextTick()

		setWidth(375)
		window.dispatchEvent(new Event('resize'))
		await Vue.nextTick()
		card(vm.$el, 'Let a signed preflight be amended').querySelector('[data-verb="stop_job"]').click()
		await Vue.nextTick()
		box = dialog(vm.$el)
		expect(box.querySelector('.nc-tower-work-confirm')).toBeNull()
		const hold = box.querySelector('.nc-tower-work-hold')
		expect(hold.disabled).toBe(true)
		await typeInto(box.querySelector('.nc-tower-work-reason'), 'stuck on the checklist')
		expect(hold.disabled).toBe(false)

		vi.useFakeTimers()
		hold.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }))
		await vi.advanceTimersByTimeAsync(4000)
		hold.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }))
		expect(axios.post).not.toHaveBeenCalled()

		hold.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }))
		await vi.advanceTimersByTimeAsync(5000)
		expect(axios.post).toHaveBeenCalledTimes(1)
		expect(axios.post.mock.calls[0][1].verb).toBe('stop_job')
		expect(axios.post.mock.calls[0][1].reason).toBe('stuck on the checklist')
		expect(axios.post.mock.calls[0][1].args).toEqual({ item: 'signed-amend' })
	})

	it('lists the old order and the new order, and a STARTed row stays put', async () => {
		fetchBoard.mockResolvedValue(board({
			queues: [{
				id: 'fu-queue',
				state: 'paused',
				paused: true,
				runner_alive: false,
				rows: [
					{ id: 'started-row', title: 'Started row', state: 'STARTED' },
					{ id: 'beta', title: 'Beta row', state: 'queued' },
					{ id: 'gamma', title: 'Gamma row', state: 'queued' },
				],
			}],
		}))
		const vm = await mount()
		const order = vm.$el.querySelector('.nc-tower-work-order')
		const ids = () => [...order.querySelectorAll('.nc-tower-work-order__row')].map((el) => el.getAttribute('data-id'))
		expect(ids()).toEqual(['started-row', 'beta', 'gamma'])
		const started = order.querySelector('[data-id="started-row"]')
		expect(started.getAttribute('data-started')).toBe('true')
		const up = [...started.querySelectorAll('button')].find((button) => button.textContent === 'Up')
		expect(up.disabled).toBe(true)
		up.click()
		await Vue.nextTick()
		expect(ids()).toEqual(['started-row', 'beta', 'gamma'])
		started.dispatchEvent(new Event('dragstart', { bubbles: true }))
		order.querySelector('[data-id="beta"]').dispatchEvent(new Event('drop', { bubbles: true }))
		await Vue.nextTick()
		expect(ids()).toEqual(['started-row', 'beta', 'gamma'])

		const beta = order.querySelector('[data-id="beta"]')
		beta.dispatchEvent(new Event('dragstart', { bubbles: true }))
		order.querySelector('[data-id="gamma"]').dispatchEvent(new Event('drop', { bubbles: true }))
		await Vue.nextTick()
		expect(ids()).toEqual(['started-row', 'gamma', 'beta'])
		const gammaDown = [...order.querySelector('[data-id="gamma"]').querySelectorAll('button')]
			.find((button) => button.textContent === 'Down')
		gammaDown.click()
		await Vue.nextTick()
		expect(ids()).toEqual(['started-row', 'beta', 'gamma'])

		const gamma = order.querySelector('[data-id="gamma"]')
		const gammaUp = [...gamma.querySelectorAll('button')].find((button) => button.textContent === 'Up')
		gammaUp.click()
		await Vue.nextTick()
		expect(ids()).toEqual(['started-row', 'gamma', 'beta'])
		order.querySelector('[data-verb="reorder_queue"]').click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		expect(box.textContent).toContain('Old: beta, gamma')
		expect(box.textContent).toContain('New: gamma, beta')
		expect(box.textContent).toContain('beta -> gamma')
		expect(box.textContent).toContain('gamma -> beta')
		box.querySelector('.nc-tower-work-confirm').click()
		await vi.waitFor(() => expect(axios.post).toHaveBeenCalled())
		expect(axios.post.mock.calls[0][1].args).toEqual({ queue: 'fu-queue', order: ['gamma', 'beta'] })
	})

	it('disables OpenClaw for a security row and shows that builder usage', async () => {
		const vm = await mount()
		card(vm.$el, 'Security review').querySelector('[data-verb="move_builder"]').click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		const select = box.querySelector('.nc-tower-work-builder-select')
		const options = [...select.options]
		expect(options.map((option) => option.value)).toEqual(['grok', 'cursor', 'openclaw'])
		expect(options.find((option) => option.value === 'openclaw').disabled).toBe(true)
		expect(options.some((option) => /claude|opus/i.test(`${option.value} ${option.textContent}`))).toBe(false)
		expect(box.textContent).toContain('SuperGrok today $2.10')
		await choose(select, 'cursor')
		expect(box.textContent).toContain('Cursor tokens 191k')
		expect(box.textContent).not.toContain('SuperGrok today $2.10')
	})

	it('shows requested then done, and a refusal with its reason', async () => {
		const vm = await mount()
		card(vm.$el, 'NC Sim multi-vehicle infra').querySelector('[data-verb="mark_grade"]').click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		const letters = [...box.querySelectorAll('.nc-tower-work-grade option')].map((option) => option.value)
		expect(letters).toEqual(['', 'A', 'B', 'C', 'D', 'F'])
		expect(box.querySelector('.nc-tower-work-confirm').disabled).toBe(true)
		await choose(box.querySelector('.nc-tower-work-grade'), 'B')
		await typeInto(box.querySelector('.nc-tower-work-note'), 'solid')
		box.querySelector('.nc-tower-work-confirm').click()
		await vi.waitFor(() => {
			expect(card(vm.$el, 'NC Sim multi-vehicle infra').textContent).toContain('requested -> done')
		})
		expect(axios.post.mock.calls[0][1].args).toEqual({ item: 'ncsim', grade: 'B' })
		expect(axios.post.mock.calls[0][1].note).toBe('solid')

		axios.get.mockResolvedValue({
			data: { ok: true, state: 'refused', reason: 'stale_board', uuid: UUID },
		})
		card(vm.$el, 'Fix the doubled name on card 166').querySelector('[data-verb="requeue_findings"]').click()
		await Vue.nextTick()
		const requeue = dialog(vm.$el)
		expect(requeue.textContent).toContain('held until Alfred writes the prompt')
		expect(requeue.querySelector('.nc-tower-work-builder-select').value).toBe('openclaw')
		requeue.querySelector('.nc-tower-work-confirm').click()
		await vi.waitFor(() => {
			expect(card(vm.$el, 'Fix the doubled name on card 166').textContent).toContain('refused (stale_board)')
		})
	})

	it('shows the exact answer and who answered first', async () => {
		const vm = await mount()
		const ask = vm.$el.querySelector('.nc-tower-work-ask')
		ask.querySelector('[data-verb="answer_needs_sarge"]').click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		expect(box.textContent).toContain('Rerun FU-1 or hold?')
		await typeInto(box.querySelector('.nc-tower-work-answer'), 'rerun after FU-6')
		expect(box.querySelector('.nc-tower-work-answer-preview').textContent).toBe('rerun after FU-6')
		box.querySelector('.nc-tower-work-confirm').click()
		await vi.waitFor(() => {
			expect(ask.textContent).toContain('requested -> done')
		})
		expect(ask.textContent).toContain('Answered first: sarge')
		expect(axios.post.mock.calls[0][1].note).toBe('rerun after FU-6')
		expect(axios.post.mock.calls[0][1].args).toEqual({ id: 't2078s13681' })
	})

	it('acknowledges without a dialog and offers undo', async () => {
		const vm = await mount()
		const problem = card(vm.$el, 'Fix the doubled name on card 166')
		problem.querySelector('[data-verb="ack_problem"]').click()
		await Vue.nextTick()
		expect(vm.$el.querySelector('.nc-tower-work-dialog')).toBeNull()
		await vi.waitFor(() => {
			expect(problem.textContent).toContain('requested -> done')
		})
		const undo = problem.querySelector('.nc-tower-work-undo')
		expect(undo).toBeTruthy()
		undo.click()
		await vi.waitFor(() => expect(axios.post).toHaveBeenCalledTimes(2))
		expect(axios.post.mock.calls[1][1].verb).toBe('ack_problem')
		expect(axios.post.mock.calls[1][1].note).toBe('undo')
		expect(axios.post.mock.calls[0][1].idempotency_key).not.toBe(axios.post.mock.calls[1][1].idempotency_key)
	})

	it('shows the 429 and 403 reasons on the control that was clicked', async () => {
		axios.post.mockRejectedValueOnce({ response: { status: 429, data: { error: 'rate_limited' } } })
		const vm = await mount()
		vm.$el.querySelector('[data-verb="fu_queue_pause"]').click()
		await Vue.nextTick()
		dialog(vm.$el).querySelector('.nc-tower-work-confirm').click()
		await vi.waitFor(() => {
			expect(vm.$el.textContent).toContain('Too many requests, wait a minute')
		})

		axios.post.mockRejectedValueOnce({ response: { status: 403, data: {} } })
		dialog(vm.$el).querySelector('.nc-tower-work-confirm').click()
		await vi.waitFor(() => {
			expect(vm.$el.textContent).toContain('Admin only')
		})
		const keys = axios.post.mock.calls.map((call) => call[1].idempotency_key)
		expect(keys[0]).toBe(keys[1])
	})

	it('does not send a second request while the first is still pending', async () => {
		let release
		axios.post.mockImplementation(() => new Promise((resolve) => {
			release = resolve
		}))
		const vm = await mount()
		vm.$el.querySelector('[data-verb="fu_queue_pause"]').click()
		await Vue.nextTick()
		const button = dialog(vm.$el).querySelector('.nc-tower-work-confirm')
		button.click()
		button.click()
		await Vue.nextTick()
		expect(axios.post).toHaveBeenCalledTimes(1)
		expect(button.disabled).toBe(true)
		release({ data: { ok: true, uuid: UUID } })
		await vi.waitFor(() => expect(axios.get).toHaveBeenCalled())
		expect(axios.post).toHaveBeenCalledTimes(1)
	})

	it.each([1280, 1024])('checks the same accepted dialog command after timeout at %i px', async (width) => {
		setWidth(width)
		const vm = await mount()
		vi.useFakeTimers()
		const active = card(vm.$el, 'NC Sim multi-vehicle infra')
		const markGrade = active.querySelector('[data-verb="mark_grade"]')
		const otherId = '22222222-2222-4222-8222-222222222222'
		axios.get.mockResolvedValue({ data: { ok: true, state: 'pending', uuid: UUID } })
		markGrade.click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		await choose(box.querySelector('.nc-tower-work-grade'), 'B')
		box.querySelector('.nc-tower-work-confirm').click()
		await vi.advanceTimersByTimeAsync(60000)

		expect(active.textContent).toContain('Timed out')
		expect(markGrade.disabled).toBe(true)
		expect(axios.post).toHaveBeenCalledTimes(1)
		const followUp = () => vm.$el.querySelector('[data-command-id="' + UUID + '"] button')
		expect(followUp().textContent).toBe('Check status')

		// The original command's status request gets an unrelated terminal reply.
		axios.get.mockResolvedValueOnce({ data: { ok: true, state: 'done', uuid: otherId } })
		followUp().click()
		await vi.advanceTimersByTimeAsync(0)
		expect(active.textContent).toContain('Command status ID did not match')
		expect(markGrade.disabled).toBe(true)
		expect(active.textContent).not.toContain('requested -> done')

		// Another card can submit a command while this one awaits its result.
		const problem = card(vm.$el, 'Fix the doubled name on card 166')
		axios.post.mockResolvedValueOnce({ data: { ok: true, uuid: otherId } })
		axios.get.mockResolvedValueOnce({ data: { ok: true, state: 'done', uuid: otherId } })
		problem.querySelector('[data-verb="ack_problem"]').click()
		await vi.advanceTimersByTimeAsync(0)
		expect(problem.textContent).toContain('requested -> done')
		expect(active.textContent).not.toContain('requested -> done')

		axios.get.mockResolvedValueOnce({ data: { ok: true, state: 'refused', uuid: UUID, reason: 'stale_board' } })
		followUp().click()
		await vi.advanceTimersByTimeAsync(0)
		expect(axios.get).toHaveBeenLastCalledWith('/apps/nc_tower/tower/workboard/command/' + UUID)
		expect(axios.post).toHaveBeenCalledTimes(2)
		expect(active.textContent).toContain('refused (stale_board)')
		expect(problem.textContent).toContain('requested -> done')
		expect(markGrade.disabled).toBe(false)
		expect(followUp()).toBeNull()
	})

	it('keeps a direct command available for a status check after a read error', async () => {
		const vm = await mount()
		vi.useFakeTimers()
		const problem = card(vm.$el, 'Fix the doubled name on card 166')
		const acknowledge = problem.querySelector('[data-verb="ack_problem"]')
		axios.get.mockRejectedValueOnce(new Error('Status unavailable'))
		acknowledge.click()
		await vi.advanceTimersByTimeAsync(0)
		expect(problem.textContent).toContain('Status unavailable')
		expect(acknowledge.disabled).toBe(true)
		const checkStatus = () => vm.$el.querySelector('[data-command-id="' + UUID + '"] button')
		axios.get.mockResolvedValueOnce({ data: { ok: true, state: 'unknown', uuid: UUID } })
		checkStatus().click()
		await vi.advanceTimersByTimeAsync(0)
		expect(problem.textContent).toContain('Status unknown')
		expect(acknowledge.disabled).toBe(true)

		checkStatus().click()
		await vi.advanceTimersByTimeAsync(0)
		expect(problem.textContent).toContain('requested -> done')
		expect(acknowledge.disabled).toBe(false)
		expect(axios.post).toHaveBeenCalledTimes(1)
	})

	it('keeps a dialog draft on its own item when another item is opened or the board refreshes', async () => {
		const vm = await mount()
		card(vm.$el, 'Let a signed preflight be amended').querySelector('[data-verb="stop_job"]').click()
		await Vue.nextTick()
		await typeInto(dialog(vm.$el).querySelector('.nc-tower-work-reason'), 'reason A')
		expect(dialog(vm.$el).textContent).toContain('Let a signed preflight be amended')

		card(vm.$el, 'NC Sim multi-vehicle infra').querySelector('[data-verb="stop_job"]').click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		expect(box.textContent).toContain('NC Sim multi-vehicle infra')
		expect(box.textContent).not.toContain('reason A')
		expect(box.querySelector('.nc-tower-work-reason').value).toBe('')
		await typeInto(box.querySelector('.nc-tower-work-reason'), 'reason B')

		fetchBoard.mockResolvedValue(board({
			items: board().items.map((item) => item.id === 'ncsim'
				? { ...item, title: 'Renamed sim job' }
				: item),
		}))
		vm.$el.querySelector('[aria-label="Refresh Active"]').click()
		await vi.waitFor(() => expect(fetchBoard).toHaveBeenCalledTimes(2))
		await Vue.nextTick()
		expect(dialog(vm.$el).textContent).toContain('NC Sim multi-vehicle infra')
		expect(dialog(vm.$el).querySelector('.nc-tower-work-reason').value).toBe('reason B')
		expect(dialog(vm.$el).textContent).not.toContain('Renamed sim job')
		expect(card(vm.$el, 'Let a signed preflight be amended').textContent).not.toContain('reason B')
	})

	it('is an NcDialog with labelled actions and closes on Escape', async () => {
		const vm = await mount()
		vm.$el.querySelector('[data-verb="fu_queue_pause"]').click()
		await Vue.nextTick()
		const box = dialog(vm.$el)
		expect(findNamed(vm, 'NcDialog')).toBeTruthy()
		expect(box.closest('[role="dialog"]') || box.getAttribute('role')).toBeTruthy()
		const cancel = box.querySelector('.nc-tower-work-cancel')
		const confirm = box.querySelector('.nc-tower-work-confirm')
		expect(cancel.tagName).toBe('BUTTON')
		expect(cancel.className).toContain('button-vue')
		expect(cancel.textContent.trim()).toBe('Cancel')
		expect(confirm.tagName).toBe('BUTTON')
		expect(confirm.className).toContain('button-vue')
		expect(confirm.textContent.trim()).toBe('Pause')
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
		await vi.waitFor(() => {
			expect(vm.$el.querySelector('.nc-tower-work-dialog')).toBeNull()
		})
		expect(axios.post).not.toHaveBeenCalled()
	})

	it('focuses the field that gates stop, grade, and deploy', async () => {
		const vm = await mount()
		card(vm.$el, 'Let a signed preflight be amended').querySelector('[data-verb="stop_job"]').click()
		await vi.waitFor(() => {
			const reason = dialog(vm.$el).querySelector('.nc-tower-work-reason')
			expect(document.activeElement).toBe(reason)
		})
		expect(findNamed(vm, 'NcTextField')).toBeTruthy()
		dialog(vm.$el).querySelector('.nc-tower-work-cancel').click()
		await Vue.nextTick()

		card(vm.$el, 'NC Sim multi-vehicle infra').querySelector('[data-verb="mark_grade"]').click()
		await vi.waitFor(() => {
			const grade = dialog(vm.$el).querySelector('.nc-tower-work-grade')
			expect(document.activeElement).toBe(grade)
		})
		dialog(vm.$el).querySelector('.nc-tower-work-cancel').click()
		await Vue.nextTick()

		card(vm.$el, 'Ship the tower').querySelector('[data-verb="approve_deploy"]').click()
		await vi.waitFor(() => {
			const typed = dialog(vm.$el).querySelector('.nc-tower-work-deploy')
			expect(document.activeElement).toBe(typed)
			expect(findNamed(vm, 'NcTextField')).toBeTruthy()
		})
	})

	it('renders board text as text when the title looks like markup', async () => {
		fetchBoard.mockResolvedValue(board({
			items: [{
				id: 'markup',
				title: '<img src=x onerror=alert(1)>',
				stage: 'failed',
				problem: 'bad',
				builder_label: 'OpenClaw',
			}],
		}))
		const vm = await mount()
		const problem = card(vm.$el, '<img src=x onerror=alert(1)>')
		expect(problem.querySelector('img')).toBeNull()
		expect(problem.textContent).toContain('<img src=x onerror=alert(1)>')
	})
})
