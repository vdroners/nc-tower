import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import { showError, showSuccess } from '@nextcloud/dialogs'
import { get, post } from '../services/api.js'
import Users from '../views/Users.vue'

/*
 * P-TWR-MGR (ALF-51 Tower F7): the Edit user dialog has no manager field, so
 * its Save must not send `managerids`. Before the fix it echoed the single
 * manager uid /edituser returned (only the FIRST of the list), and saveuser
 * replaced the whole manager list with that one value: a second manager was
 * dropped and a user with none got [""] on every save.
 *
 * Real mount of Users.vue, real NcButton / NcActionButton / NcTextField.
 * Only popover positioning (NcActions) and the modal (NcDialog) are replaced.
 */

vi.mock('../services/api.js', () => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('@nextcloud/dialogs', () => ({ showError: vi.fn(), showSuccess: vi.fn() }))

vi.mock('@nextcloud/vue/dist/Components/NcActions.js', () => ({
	default: {
		render(h) {
			return h('div', this.$slots.default)
		},
	},
}))

vi.mock('@nextcloud/vue/dist/Components/NcDialog.js', () => ({
	default: {
		props: ['open', 'name'],
		render(h) {
			if (!this.open) {
				return null
			}
			return h('section', { attrs: { role: 'dialog', 'aria-label': this.name } }, [
				...(this.$slots.default || []),
				h('footer', this.$slots.actions),
			])
		},
	},
}))

// Fixture accounts only. alice has two managers (mgr-one, mgr-two); /edituser
// returns only the first, as the PHP does. bob has none.
const USERS = {
	alice: {
		uid: 'alice',
		displayname: 'Alice Fixture',
		email: 'alice@example.test',
		quota: '5 GB',
		managerids: 'mgr-one',
		groups: ['pilots', 'crew'],
		admingroups: ['crew'],
		used: '1 GB',
	},
	bob: {
		uid: 'bob',
		displayname: 'Bob Fixture',
		email: 'bob@example.test',
		quota: 'none',
		managerids: '',
		groups: [],
		admingroups: [],
		used: '',
	},
}

let vm

async function flush() {
	for (let i = 0; i < 4; i++) {
		await new Promise((resolve) => setTimeout(resolve, 0))
		await Vue.nextTick()
	}
}

async function mount(width) {
	window.innerWidth = width
	window.dispatchEvent(new Event('resize'))
	const el = document.createElement('div')
	document.body.appendChild(el)
	vm = new Vue({ render: (h) => h(Users) }).$mount(el)
	await flush()
}

function buttonByText(root, text) {
	return [...root.querySelectorAll('button')].find((button) => button.textContent.trim() === text)
}

async function openEditFor(uid) {
	const row = [...vm.$el.querySelectorAll('tr')].find((tr) => tr.textContent.includes(USERS[uid].displayname))
	expect(row, `row for ${uid}`).toBeTruthy()
	buttonByText(row, 'Edit').click()
	await flush()
	const dialog = document.querySelector(`[role="dialog"][aria-label="Edit ${uid}"]`)
	expect(dialog, `edit dialog for ${uid}`).toBeTruthy()
	return dialog
}

async function save(dialog) {
	buttonByText(dialog, 'Save').click()
	await flush()
	const calls = post.mock.calls.filter(([path]) => path === '/saveuser')
	expect(calls).toHaveLength(1)
	return calls[0][1]
}

beforeEach(() => {
	vi.clearAllMocks()
	get.mockImplementation(async (path) => {
		if (path === '/usercount') {
			return {
				userCount: 2,
				adminCount: 0,
				users: Object.values(USERS).map((u) => ({
					uid: u.uid,
					displayname: u.displayname,
					email: u.email,
					used: u.used,
					used_bytes: 0,
					isadmin: false,
					status: false,
				})),
				groups: [],
			}
		}
		if (path === '/isnoti') {
			return { isnoti: 'false' }
		}
		const match = path.match(/^\/edituser\/(.+)$/)
		if (match) {
			const user = USERS[decodeURIComponent(match[1])]
			return { user: user ? [user] : -1 }
		}
		throw new Error(`unexpected GET ${path}`)
	})
	post.mockResolvedValue({ ok: true })
})

afterEach(() => {
	vm?.$destroy()
	vm = null
	document.body.innerHTML = ''
})

describe.each([1280, 1024])('Users edit save at %ipx (P-TWR-MGR)', (width) => {
	it('the edit dialog shows no manager field', async () => {
		await mount(width)
		const dialog = await openEditFor('alice')
		const labels = [...dialog.querySelectorAll('label')].map((label) => label.textContent.trim().toLowerCase())
		expect(labels.length).toBeGreaterThan(0)
		expect(labels.some((text) => text.includes('manager'))).toBe(false)
	})

	it('does not send managerids for a user with managers', async () => {
		await mount(width)
		const dialog = await openEditFor('alice')
		const body = await save(dialog)

		expect(Object.prototype.hasOwnProperty.call(body, 'managerids')).toBe(false)
		// Every field the form does own still goes out unchanged (trap 22).
		expect(body).toEqual({
			uid: 'alice',
			displayname: 'Alice Fixture',
			password: '',
			email: 'alice@example.test',
			groups: ['pilots', 'crew'],
			admingroups: ['crew'],
			quota: '5 GB',
		})
		expect(showSuccess).toHaveBeenCalledWith('Saved alice')
		expect(showError).not.toHaveBeenCalled()
	})

	it('does not send managerids for a user with no managers', async () => {
		await mount(width)
		const dialog = await openEditFor('bob')
		const body = await save(dialog)

		expect(Object.prototype.hasOwnProperty.call(body, 'managerids')).toBe(false)
		expect(body).toEqual({
			uid: 'bob',
			displayname: 'Bob Fixture',
			password: '',
			email: 'bob@example.test',
			groups: [],
			admingroups: [],
			quota: 'none',
		})
	})
})
