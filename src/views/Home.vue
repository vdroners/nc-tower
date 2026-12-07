<template>
	<div class="nc-tower-view">
		<StatusBanner :level="verdict.level"
			:count="verdict.items.length"
			:facts="facts"
			:updated="updatedAt"
			:busy="busy"
			@refresh="refreshAll" />

		<!-- Connectivity failures go directly under the verdict: when the sidecar
		     is down the cards below read "—" and, buried under the chart, the
		     operator had no explanation until they scrolled. -->
		<NcNoteCard v-if="sidecarDown" type="error">
			The NC Tower sidecar is not answering — host, Docker and stack views will be
			empty until it is back. Check the <code>nc_tower_sidecar</code> container and that
			<code>nc_tower_sidecar_token</code> matches <code>sidecar/.env</code>.
		</NcNoteCard>
		<NcNoteCard v-if="ncApiDown" type="warning">
			Some Nextcloud Tower APIs failed ({{ ncApiErrors.join(', ') }}). Cards may show “—” until those endpoints recover.
		</NcNoteCard>

		<AttentionList :items="verdict.items" />

		<!-- Work board tile: one glanceable row an admin can read before clicking
		     anywhere. Problems are grouped by reason, so repeated warnings collapse
		     into one line carrying a count, and each free-tier provider gets a
		     health dot. Reads the same schema-1 body the Work tab polls. -->
		<section class="nc-tower-timeline-card nc-tower-work-tile">
			<h3 class="nc-tower-timeline-card__title">Work board</h3>
			<a v-if="work.ok" class="nc-tower-work-tile__body" :href="url('work')">
				<span class="nc-tower-work-tile__count">
					<SeverityDot :level="work.dotLevel" />
					<strong>{{ work.problems.total || 'No' }}</strong>
					problem{{ work.problems.total === 1 ? '' : 's' }}
				</span>
				<span v-if="work.problems.reasons.length" class="nc-tower-work-tile__reasons">
					<span v-for="line in work.problems.reasons" :key="line.reason"
						class="nc-tower-work-tile__reason">{{ line.count }} × {{ line.reason }}</span>
				</span>
				<span v-else class="nc-tower-muted">nothing queued for action</span>
				<span v-if="work.providers.length" class="nc-tower-work-tile__providers">
					<span v-for="dot in work.providers" :key="dot.provider"
						class="nc-tower-work-tile__provider" :title="dot.label">
						<SeverityDot :level="dot.dotLevel" />
						{{ dot.provider }}
					</span>
				</span>
				<span v-if="work.freeHint" class="nc-tower-work-tile__free nc-tower-muted">{{ work.freeHint }}</span>
			</a>
			<!-- A missing board or an ok:false body still renders: Home should not
			     break because the collector has not written the file yet. -->
			<a v-else class="nc-tower-work-tile__empty" :href="url('work')">
				<span>{{ work.reason }}</span>
				<strong class="nc-tower-work-tile__link">Open the Work tab→</strong>
			</a>
		</section>

		<div class="nc-tower-cards">
			<a v-for="card in cards" :key="card.id" class="nc-tower-card" :href="url(card.route)">
				<span class="nc-tower-card__label">{{ card.label }}</span>
				<strong class="nc-tower-card__value">{{ card.value }}</strong>
				<span class="nc-tower-card__note">{{ card.note }}</span>
			</a>
		</div>

		<section class="nc-tower-timeline-card">
			<h3 class="nc-tower-timeline-card__title">Last 24 hours</h3>
			<!-- Totals sit next to the bars: a colour hint alone leaves an operator
			     reading legend swatches to learn how bad the window was. Hide them
			     with the bars, so an empty window reads as one sentence rather
			     than that sentence plus "0 warning · 0 critical". -->
			<p v-if="timelineTotals.total" class="nc-tower-timeline-card__totals">
				<strong class="nc-tower-timeline-card__total--warn">{{ timelineTotals.warn }} warning</strong>
				<span class="nc-tower-muted"> · </span>
				<strong class="nc-tower-timeline-card__total--crit">{{ timelineTotals.crit }} critical</strong>
				 in the last 24 hours
			</p>
			<TowerChart v-if="timelineTotals.total"
				type="bar"
				:labels="timelineLabels"
				:datasets="timelineDatasets"
				:height="130"
				show-legend
				title="Ops alerts by hour" />
			<p v-else class="nc-tower-muted">No ops alerts recorded in the last 24 hours.</p>
		</section>
	</div>
</template>

<script>
import { generateUrl } from '@nextcloud/router'
import NcNoteCard from '@nextcloud/vue/dist/Components/NcNoteCard.js'
import AttentionList from '../components/AttentionList.vue'
import SeverityDot from '../components/SeverityDot.vue'
import TowerChart from '../components/TowerChart.vue'
import StatusBanner from '../components/StatusBanner.vue'
import { get } from '../services/api.js'
import { listAppUpdates } from '../services/appstoreOcs.js'
import fmt from '../services/format.js'
import { fetchBoard, freetierInfo } from '../services/workboard.js'
import { assess } from '../services/health.js'
import Poller from '../services/poll.js'
import { problemSummary, providerDots } from '../services/workboardTile.js'

const POLL_MS = 30000

/** Dot the tile paints next to the problem count. */
const DOTS = Object.freeze({
	green: 'ok',
	amber: 'warn',
	red: 'crit',
	unknown: 'idle',
})

const SEVERITY_RANK = Object.freeze({ red: 0, amber: 1, green: 2, unknown: 3 })

/**
 * @param {string} level dot level
 * @return {number}
 */
function rank(level) {
	return SEVERITY_RANK[level] != null ? SEVERITY_RANK[level] : SEVERITY_RANK.unknown
}

/** What freetierInfo returns when the board has no freetier object. */
const MISSING_FREE_LINE = freetierInfo(null).freeLine

/**
 * One muted fact for the Home tile: free lanes N busy · OR X left.
 * A missing freetier object omits the line. A reported zero stays visible.
 *
 * @param {object|null|undefined} board raw body, or the {ok, data} wrapper
 * @return {string}
 */
function freeLaneHint(board) {
	const info = freetierInfo(board)
	if (!info || info.freeLine === MISSING_FREE_LINE) {
		return ''
	}
	const left = info.orRemaining == null ? '—' : info.orRemaining
	return `free lanes ${info.laneBusy} busy · OR ${left} left`
}

/**
 * Landing page: the same verdict Ops computes, plus one tile per area so an
 * operator can see where to go before clicking anything.
 */
export default {
	name: 'Home',
	components: { AttentionList, NcNoteCard, SeverityDot, StatusBanner, TowerChart },
	data() {
		return {
			host: {},
			containers: {},
			smart: {},
			inbox: {},
			system: {},
			users: {},
			updates: {},
			hostUpdates: {},
			busy: false,
			updatedAt: '',
			sidecarDown: false,
			ncApiErrors: [],
			timeline: {},
			board: null,
			boardError: '',
		}
	},
	computed: {
		ncApiDown() {
			return this.ncApiErrors.length > 0
		},
		verdict() {
			return assess({
				host: this.host,
				containers: this.containers,
				smart: this.smart,
				inbox: this.inbox,
				system: this.system,
				updates: this.updates,
			})
		},
		facts() {
			const out = []
			if (this.system.nc_version) {
				out.push(`Nextcloud ${this.system.nc_version}`)
			}
			if (this.system.ram_percent) {
				out.push(`RAM ${this.system.ram_percent}`)
			}
			if (this.host.uptime_s) {
				out.push(`up ${fmt.duration(this.host.uptime_s)}`)
			}
			return out
		},
		opsAlertCount() {
			// inbox_recent can arrive as {} or [null]; keep only usable rows so the
			// card renders instead of throwing and stalling the verdict banner.
			const recent = Array.isArray(this.inbox.inbox_recent)
				? this.inbox.inbox_recent.filter((row) => row && typeof row === 'object')
				: []
			const counted = recent.filter((row) => {
				const status = String(row.status || '').toLowerCase()
				return status === 'warn' || status === 'crit' || status === 'critical'
			}).length
			if (counted) {
				return counted
			}
			return (this.inbox.critical_recent || []).length
		},
		opsAlertNote() {
			const crit = (this.inbox.critical_recent || []).length
			if (crit) {
				return `${crit} critical`
			}
			return 'warn + critical'
		},
		timelineBuckets() {
			// One bucket per epoch hour for the last 24, so a quiet night reads
			// as a flat line. Pacific hours fall on epoch hours, including both
			// repeated autumn hours. Labels are applied to those instants later,
			// so the browser zone cannot move midnight or collapse the overlap.
			const end = fmt.epochHour(Date.now())
			if (end == null) {
				return []
			}
			const buckets = []
			for (let i = 23; i >= 0; i--) {
				buckets.push({ at: end - i * 3600000, warn: 0, crit: 0 })
			}
			const byAt = new Map(buckets.map((bucket) => [bucket.at, bucket]))
			for (const event of this.timeline.events || []) {
				const ts = Number(event.ts)
				if (!Number.isFinite(ts)) {
					continue
				}
				const bucket = byAt.get(fmt.epochHour(ts * 1000))
				if (!bucket) {
					continue
				}
				const status = String(event.status || '').toLowerCase()
				if (status === 'crit' || status === 'critical') {
					bucket.crit++
				} else if (status === 'warn' || status === 'warning') {
					// Ops.vue reads this field the same way: the sidecar emits
					// both spellings, and dropping one undercounts the window.
					bucket.warn++
				}
			}
			return buckets
		},
		timelineLabels() {
			return this.timelineBuckets.map((bucket) => fmt.hourLabel(bucket.at))
		},
		timelineTotals() {
			// Textual twin of the two chart series, so the severity split is
			// readable without matching legend swatches to bar heights.
			const buckets = this.timelineBuckets
			const warn = buckets.reduce((sum, b) => sum + b.warn, 0)
			const crit = buckets.reduce((sum, b) => sum + b.crit, 0)
			return { warn, crit, total: warn + crit }
		},
		timelineDatasets() {
			const buckets = this.timelineBuckets
			return [
				{ label: 'Warnings', data: buckets.map((b) => b.warn), backgroundColor: 'var(--color-warning)' },
				{ label: 'Critical', data: buckets.map((b) => b.crit), backgroundColor: 'var(--color-error)' },
			]
		},
		updatesRollup() {
			// One number for "is anything behind?" spanning the three sources that
			// otherwise live on three tabs: apt packages (Host), Nextcloud apps
			// (Apps, via OCS) and the Nextcloud core release (System).
			const apt = Number(this.hostUpdates.count || 0)
			const apps = this.updates.available === false ? 0 : Number(this.updates.appscount || 0)
			const core = (this.system.nc_updateCheckAvailable && this.system.nc_updateAvailable) ? 1 : 0
			const parts = []
			if (apt) parts.push(`${apt} apt`)
			if (apps) parts.push(`${apps} app${apps > 1 ? 's' : ''}`)
			if (core) parts.push('core')
			let note = parts.length ? parts.join(' · ') : 'up to date'
			if (this.updates.malformed) {
				note = parts.length ? `${parts.join(' · ')} · listing incomplete` : 'listing incomplete'
			}
			return { total: apt + apps + core, note }
		},
		work() {
			// The whole tile reads through this one object: a board that is absent
			// or errored turns into a reason string, so the template has a single
			// ok flag to branch on and never touches a possibly-null board.
			const board = this.board
			const error = this.boardError
			if (error) {
				return { ok: false, reason: error, problems: { total: 0, reasons: [] }, providers: [], freeHint: '' }
			}
			if (!board || typeof board !== 'object') {
				return {
					ok: false,
					reason: 'The work board has not reported yet.',
					problems: { total: 0, reasons: [] },
					providers: [],
					freeHint: '',
				}
			}
			if (board.ok === false) {
				const detail = typeof board.reason === 'string' && board.reason.trim() ? board.reason.trim() : ''
				return {
					ok: false,
					reason: detail ? `Work board: ${detail}` : 'The work board reported no data.',
					problems: { total: 0, reasons: [] },
					providers: [],
					freeHint: '',
				}
			}
			const dots = providerDots(board)
			// Worst dot on the tile decides the severity dot next to the count.
			// rank() is lower for the worse dot, so the smaller rank wins.
			const level = dots.length
				? dots.reduce((worst, dot) => (rank(dot.level) < rank(worst) ? dot.level : worst), dots[0].level)
				: 'unknown'
			return {
				ok: true,
				reason: '',
				dotLevel: DOTS[level] || DOTS.unknown,
				problems: problemSummary(board),
				providers: dots,
				freeHint: freeLaneHint(board),
			}
		},
		cards() {
			const counts = this.containers.counts || {}
			const smartDisks = this.smart.disks || []
			return [
				{
					id: 'ops',
					label: 'Containers',
					value: counts.total != null ? `${counts.running || 0}/${counts.total}` : '—',
					note: 'running',
					route: 'ops',
				},
				{
					id: 'smart',
					label: 'Drives',
					value: smartDisks.length ? `${smartDisks.filter((d) => d.health === 'PASS').length}/${smartDisks.length}` : '—',
					note: 'SMART PASS',
					route: 'ops',
				},
				{
					id: 'host',
					label: 'CPU',
					value: this.host.cpu_pct != null ? `${this.host.cpu_pct}%` : '—',
					note: this.host.package_temp_c != null ? `${this.host.package_temp_c}°C package` : 'host load',
					route: 'host',
				},
				{
					id: 'users',
					label: 'Users',
					value: this.users.userCount != null ? String(this.users.userCount) : '—',
					note: `${this.users.adminCount || 0} admin`,
					route: 'user',
				},
				{
					id: 'updates',
					label: 'Updates',
					value: this.updatesRollup.total != null ? String(this.updatesRollup.total) : '—',
					note: this.updatesRollup.note,
					route: 'host',
				},
				{
					id: 'inbox',
					label: 'Ops alerts',
					value: String(this.opsAlertCount),
					note: this.opsAlertNote,
					route: 'ops',
				},
			]
		},
	},
	created() {
		// Not in data(): observing timer handles and a Map buys nothing.
		this.poller = new Poller()
		const p = this.poller
		p.add('containers', () => this.fetch('containers', '/tower/containers'), 30000)
		p.add('host', () => this.fetch('host', '/tower/host'), 30000)
		p.add('inbox', () => this.fetch('inbox', '/tower/ops-inbox'), 60000)
		p.add('timeline', () => this.fetch('timeline', '/tower/ops-timeline?hours=24'), 300000)
		p.add('hostUpdates', () => this.fetch('hostUpdates', '/tower/updates'), 300000)
		p.add('system', () => this.fetch('system', '/systeminfo'), 120000)
		p.add('users', () => this.fetch('users', '/usercount'), 300000)
		p.add('updates', () => this.fetchUpdates(), 300000)
		p.add('smart', () => this.fetch('smart', '/tower/smart'), 300000)
		// The Work tab owns its own 30 s poll; the Home tile reads the same
		// schema-1 board at the same cadence, and the Poller already skips a tick
		// while the page is hidden.
		p.add('board', () => this.fetchBoard(), POLL_MS)
		p.start()
	},
	beforeDestroy() {
		this.poller.stop()
	},
	methods: {
		/**
		 * @param {string} [name] section to refresh; omit for all
		 * @return {Promise<void>}
		 */
		refresh(name) {
			return this.poller.refresh(name)
		},
		clearNcError(label) {
			this.ncApiErrors = this.ncApiErrors.filter((item) => item !== label)
		},
		noteNcError(label) {
			if (!this.ncApiErrors.includes(label)) {
				this.ncApiErrors = [...this.ncApiErrors, label]
			}
		},
		async fetch(key, path) {
			try {
				this[key] = await get(path)
				this.updatedAt = new Date().toLocaleTimeString()
				if (path.startsWith('/tower/')) {
					this.sidecarDown = false
				} else {
					this.clearNcError(key)
				}
			} catch (error) {
				if (path.startsWith('/tower/') && (error.data?.error === 'sidecar_unavailable' || error.status === 502)) {
					this.sidecarDown = true
				} else if (!path.startsWith('/tower/')) {
					this.noteNcError(key)
				}
			}
		},
		async fetchBoard() {
			try {
				this.board = await fetchBoard()
				this.boardError = ''
				this.updatedAt = new Date().toLocaleTimeString()
				this.sidecarDown = false
			} catch (error) {
				// A 502 or sidecar_unavailable here is the same sidecar being down
				// that the other tower sections report, so it reuses that banner
				// rather than adding a second one.
				this.board = null
				this.boardError = error && error.message ? error.message : 'Could not load the work board'
				if (error.data?.error === 'sidecar_unavailable') {
					this.sidecarDown = true
				}
			}
		},
		async fetchUpdates() {
			try {
				this.updates = await listAppUpdates()
				this.updatedAt = new Date().toLocaleTimeString()
				this.clearNcError('updates')
			} catch (error) {
				this.updates = {
					available: false,
					apps: [],
					appscount: 0,
					message: error.message,
				}
				this.noteNcError('updates')
			}
		},
		async refreshAll() {
			this.busy = true
			try {
				await this.poller.refresh()
			} finally {
				this.busy = false
			}
		},
		url(route) {
			return generateUrl(`/apps/nc_tower/${route}`)
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-timeline-card {
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, 8px);
	background: var(--color-main-background);
	padding: 10px 14px 12px;
	margin-bottom: 14px;

	&__title {
		margin: 0 0 8px;
		font-size: 1em;
		color: var(--color-text-maxcontrast);
	}

	// Same tokens the chart bars resolve to, so a reader who matches the
	// wording to the bars is not misled by a different palette.
	&__total--warn {
		color: var(--color-warning);
	}

	&__total--crit {
		color: var(--color-error);
	}

	&__totals {
		margin: 0 0 8px;
		font-size: 0.9em;
	}
}

.nc-tower-work-tile {
	&__body,
	&__empty {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px 14px;
		text-decoration: none;
		color: var(--color-main-text);
	}

	&__body:hover &__link,
	&__empty:hover &__link {
		text-decoration: underline;
	}

	&__count {
		display: inline-flex;
		align-items: center;
		gap: 6px;

		strong {
			font-size: 1.3em;
		}
	}

	&__reasons {
		display: inline-flex;
		flex-wrap: wrap;
		gap: 4px 10px;
		color: var(--color-text-maxcontrast);
		font-size: 0.85em;
	}

	&__providers {
		display: inline-flex;
		flex-wrap: wrap;
		gap: 4px 12px;
		margin-inline-start: auto;
		font-size: 0.8em;
		color: var(--color-text-maxcontrast);
	}

	&__provider {
		display: inline-flex;
		align-items: center;
		gap: 5px;
	}

	&__free {
		flex-basis: 100%;
	}

	&__empty {
		color: var(--color-text-maxcontrast);
		font-size: 0.9em;

		.nc-tower-work-tile__link {
			color: var(--color-primary-element);
		}
	}
}

.nc-tower-cards {
	display: grid;
	grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
	gap: 10px;
	margin-bottom: 14px;
}

.nc-tower-card {
	display: flex;
	flex-direction: column;
	gap: 2px;
	padding: 14px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, 8px);
	background: var(--color-main-background);
	text-decoration: none;
	color: var(--color-main-text);

	&:hover {
		background: var(--color-background-hover);
		border-color: var(--color-primary-element);
	}

	&__label {
		color: var(--color-text-maxcontrast);
		font-size: 0.85em;
	}

	&__value {
		font-size: 1.6em;
		line-height: 1.2;
	}

	&__note {
		color: var(--color-text-maxcontrast);
		font-size: 0.8em;
	}
}
</style>
