import axios from '@nextcloud/axios'
import { generateOcsUrl } from '@nextcloud/router'

/**
 * Client-side App Store listing/update via the shipped `appstore` OCS API.
 * Tower PHP stays OCP-only (no OC\Installer).
 */

const OCS_HEADERS = { 'OCS-APIRequest': 'true' }

/**
 * Prompt for password when NC requires confirmation for store mutations.
 *
 * @return {Promise<void>}
 */
function confirmPassword() {
	return new Promise((resolve, reject) => {
		const api = typeof window !== 'undefined' ? window.OC?.PasswordConfirmation : null
		if (!api?.requirePasswordConfirmation) {
			resolve()
			return
		}
		if (typeof api.requiresPasswordConfirmation === 'function' && !api.requiresPasswordConfirmation()) {
			resolve()
			return
		}
		api.requirePasswordConfirmation(resolve, {}, reject)
	})
}

/**
 * @param {Error} error axios error
 * @return {Error}
 */
function normalise(error) {
	const data = error?.response?.data || {}
	const ocs = data.ocs?.meta || {}
	const status = error?.response?.status
	const message = ocs.message || data.message || data.error || error?.message || 'appstore request failed'
	const wrapped = new Error(status ? `${message} (HTTP ${status})` : message)
	wrapped.status = status
	wrapped.data = data
	return wrapped
}

/**
 * @return {Promise<*>} raw OCS data payload, which may not be a list
 */
async function readAppRows() {
	const { data } = await axios.get(generateOcsUrl('/apps/appstore/api/v1/apps'), {
		headers: OCS_HEADERS,
	})
	return data?.ocs?.data
}

/**
 * @return {Promise<object[]>} installed apps from appstore OCS
 */
export async function listApps() {
	try {
		const rows = await readAppRows()
		return Array.isArray(rows) ? rows : []
	} catch (error) {
		throw normalise(error)
	}
}

/**
 * An app row is usable only with a string id: a row like {} carries no
 * identity, so it can never be a genuine update (or a genuine no-update).
 *
 * @param {*} app raw store row
 * @return {boolean}
 */
function usableAppRow(app) {
	return !!app && typeof app === 'object' && typeof app.id === 'string' && app.id !== ''
}

/**
 * Map usable store rows to the pending-update shape Home and Apps render.
 *
 * @param {object[]} apps rows that passed usableAppRow
 * @return {object[]}
 */
function pendingFrom(apps) {
	return apps
		.filter((app) => app.update)
		.map((app) => ({
			id: app.id,
			appid: app.id,
			name: typeof app.name === 'string' ? app.name : (app.id || ''),
			version: app.version || '',
			updateVersion: app.update,
			icon: app.preview || app.icon || '',
			update: app.update,
		}))
}

/**
 * Apps that have a non-empty `update` version string from the store.
 * A row without a usable id is rejected. If any row is unusable, the result
 * is malformed: it is not a genuine "zero updates" even when no usable row
 * has a pending update. A listing whose every row is usable and none of
 * those rows have an update stays a real zero.
 *
 * @return {Promise<{available: boolean, apps: object[], appscount: number, malformed?: boolean, message?: string}>}
 */
export async function listAppUpdates() {
	let rows
	try {
		rows = await readAppRows()
	} catch (error) {
		throw normalise(error)
	}
	if (!Array.isArray(rows)) {
		return {
			available: false,
			apps: [],
			appscount: 0,
			malformed: true,
			message: 'app listing was not a list',
		}
	}
	const usable = rows.filter(usableAppRow)
	const pending = pendingFrom(usable)
	if (usable.length !== rows.length) {
		return {
			available: usable.length > 0,
			apps: pending,
			appscount: pending.length,
			malformed: true,
			message: 'app listing has unusable rows',
		}
	}
	return {
		available: true,
		apps: pending,
		appscount: pending.length,
	}
}

/**
 * @param {string} appId
 * @return {Promise<object>} OCS data payload
 */
export async function updateApp(appId) {
	await confirmPassword()
	try {
		const { data } = await axios.post(
			generateOcsUrl('/apps/appstore/api/v1/apps/update'),
			{ appId },
			{ headers: OCS_HEADERS },
		)
		const meta = data?.ocs?.meta
		if (meta && meta.statuscode >= 400) {
			throw new Error(meta.message || 'update failed')
		}
		return data?.ocs?.data ?? {}
	} catch (error) {
		throw normalise(error)
	}
}

export default { listApps, listAppUpdates, updateApp }
