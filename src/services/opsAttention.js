/**
 * The complete Ops attention dataset, for the nav CRIT badge on pages that do
 * not run the Ops poller. The keys are exactly the `assess()` inputs Ops.vue
 * passes in its verdict (host, containers, SMART, GPU, RAID via storage,
 * certificate/posture, kernel log, Nextcloud setup checks, ...), so the badge
 * and the Ops verdict cannot disagree about which sources count. On the Ops
 * page itself Ops.vue reports its own count (ops-crit-count) and this is not
 * fetched at all.
 *
 * The app-update list is left out on purpose: it only ever produces WARN.
 */
import { get } from './api.js'
import { assess, CRIT } from './health.js'
import { loadSnoozes, partitionItems } from './attentionSnooze.js'

export const OPS_ATTENTION_FEEDS = [
	{ key: 'containers', path: '/tower/containers' },
	{ key: 'host', path: '/tower/host' },
	{ key: 'gpu', path: '/tower/gpu' },
	{ key: 'chassisFan', path: '/tower/chassis-fan' },
	{ key: 'inbox', path: '/tower/ops-inbox' },
	{ key: 'backup', path: '/tower/backup' },
	{ key: 'smartHistory', path: '/tower/smart/history', params: { hours: 24 } },
	{ key: 'storage', path: '/tower/storage' },
	{ key: 'posture', path: '/tower/posture' },
	{ key: 'kernelLog', path: '/tower/kernel-log', params: { minutes: 1440 } },
	{ key: 'hardware', path: '/tower/hardware' },
	{ key: 'ncJobs', path: '/ncadmin/jobs' },
	{ key: 'ncSetup', path: '/ncadmin/setupchecks' },
	{ key: 'ncBruteforce', path: '/ncadmin/bruteforce' },
	{ key: 'ncShares', path: '/ncadmin/shares' },
	{ key: 'smart', path: '/tower/smart' },
	{ key: 'packages', path: '/tower/packages' },
	{ key: 'system', path: '/systeminfo' },
]

/**
 * @return {Promise<{data: object, failed: string[]}>} loaded feeds by assess() key, and the keys that could not be read
 */
export async function fetchOpsAttention() {
	const results = await Promise.allSettled(OPS_ATTENTION_FEEDS.map((feed) => get(feed.path, feed.params)))
	const data = {}
	const failed = []
	results.forEach((result, i) => {
		const { key } = OPS_ATTENTION_FEEDS[i]
		if (result.status === 'fulfilled') {
			data[key] = result.value
		} else {
			failed.push(key)
		}
	})
	return { data, failed }
}

/**
 * @param {Array<object>} items attention items
 * @return {number} CRIT rows still visible after the snooze partition (CRIT is never snoozed)
 */
export function critCountOfItems(items) {
	const { visible } = partitionItems(items, loadSnoozes())
	return visible.filter((item) => item.severity === CRIT).length
}

/**
 * @param {object} data assess() input
 * @return {number}
 */
export function opsCritCount(data) {
	return critCountOfItems(assess(data).items)
}
