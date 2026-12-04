<template>
	<div id="nc-tower-root">
		<a href="#nc-tower-main" class="nc-tower-skip">Skip to main content</a>

		<nav class="nc-tower-nav" aria-label="NC Tower">
			<div class="nc-tower-nav__brand">
				<NcTowerIcon name="radar" :size="22" class="nc-tower-nav__mark" />
				<span class="nc-tower-nav__name">NC Tower</span>
			</div>
			<div class="nc-tower-nav__tabs">
				<div v-for="group in tabGroups"
					:key="group.id"
					class="nc-tower-nav__group"
					role="group"
					:aria-label="group.label">
					<span class="nc-tower-nav__group-label">{{ group.label }}</span>
					<a v-for="tab in group.tabs"
						:key="tab.id"
						class="nc-tower-nav__tab"
						:class="{ 'is-active': tab.id === page }"
						:href="url(tab.route)"
						:aria-current="tab.id === page ? 'page' : null">
						<NcTowerIcon :name="tab.icon" :size="16" class="nc-tower-nav__tab-icon" />
						<span class="nc-tower-nav__tab-label">{{ tab.label }}</span>
						<span v-if="tab.id === 'work' && workProblems > 0"
							class="nc-tower-nav__badge"
							:aria-label="workProblems + ' problems'">{{ workProblems }}</span>
						<span v-if="tab.id === 'work' && needsSarge > 0"
							class="nc-tower-nav__sarge"
							:aria-label="needsSarge + ' need Sarge'">{{ needsSarge }}</span>
						<span v-else-if="tab.id === 'work' && needsSargeUnknown"
							class="nc-tower-nav__sarge nc-tower-nav__sarge--unknown"
							aria-label="Needs Sarge status unknown">?</span>
						<span v-if="tab.id === 'ops' && opsFetched && opsCrit > 0"
							class="nc-tower-nav__crit"
							:aria-label="opsCrit + ' Ops critical'">{{ opsCrit }}</span>
						<span v-else-if="tab.id === 'ops' && opsUnknown"
							class="nc-tower-nav__crit nc-tower-nav__crit--unknown"
							aria-label="Ops status unknown">?</span>
					</a>
				</div>
			</div>
		</nav>

		<main id="nc-tower-main" class="nc-tower-main">
			<component :is="view"
				@problem-count="workProblems = $event"
				@needs-sarge-count="onNeedsSargeCount"
				@ops-crit-count="onOpsCritCount" />
		</main>
	</div>
</template>

<script>
import { generateUrl } from '@nextcloud/router'
import NcTowerIcon from './components/NcTowerIcon.vue'
import Poller from './services/poll.js'
import { fetchOpsAttention, opsCritCount } from './services/opsAttention.js'
import { buildSections, fetchBoard, headerInfo } from './services/workboard.js'
import Apps from './views/Apps.vue'
import Home from './views/Home.vue'
import Host from './views/Host.vue'
import Ops from './views/Ops.vue'
import System from './views/System.vue'
import Tools from './views/Tools.vue'
import Users from './views/Users.vue'
import Work from './views/Work.vue'

const VIEWS = { home: Home, apps: Apps, system: System, users: Users, ops: Ops, host: Host, tools: Tools, work: Work }

/** Same cadence as the Work page poll. Home already shows the count on its tile. */
const WORK_PROBLEM_POLL_MS = 30000

/** Nav groups. Visual separators + accessible group names, same tab order. */
const TAB_GROUPS = [
	{
		id: 'operate',
		label: 'Operate',
		tabs: [
			{ id: 'home', label: 'Home', route: '', icon: 'home' },
			{ id: 'ops', label: 'Ops', route: 'ops', icon: 'activity' },
			{ id: 'work', label: 'Work', route: 'work', icon: 'clipboard' },
		],
	},
	{
		id: 'infrastructure',
		label: 'Infrastructure',
		tabs: [
			{ id: 'host', label: 'Host', route: 'host', icon: 'server' },
			{ id: 'apps', label: 'Apps', route: 'apps', icon: 'grid' },
			{ id: 'system', label: 'System', route: 'system', icon: 'settings' },
		],
	},
	{
		id: 'admin',
		label: 'Admin',
		tabs: [
			{ id: 'users', label: 'Users', route: 'user', icon: 'users' },
			{ id: 'tools', label: 'Tools', route: 'tools', icon: 'toolbox' },
		],
	},
]

/**
 * Eight server-rendered routes each mount this one bundle and pass their
 * identity through data-page. Nav items stay plain anchors: deep links and
 * hard refresh keep working with no router and no catch-all route, and the
 * bundle is cached across tabs.
 *
 * The Work badge pair is the reason to open Work. On the Work page,
 * Work.vue owns the board poll and reports both numbers through
 * problem-count and needs-sarge-count, so App never polls the board there
 * (one snapshot, no race). Every other page polls the board here so both
 * badges are visible before Work is open.
 *
 * The Ops CRIT badge uses the same rule: on the Ops page, Ops.vue owns the
 * feeds and reports its own verdict through ops-crit-count. Every other page
 * polls the full Ops attention dataset (services/opsAttention.js) so SMART,
 * GPU, RAID, certificate, kernel-log and setup-check CRIT rows count too.
 * If some feed cannot be read and nothing CRIT was found in the rest, the
 * badge shows "?", never zero.
 */
export default {
	name: 'App',
	components: { Home, Apps, System, Users, Ops, Host, Tools, Work, NcTowerIcon },
	props: {
		page: {
			type: String,
			default: 'home',
		},
	},
	data() {
		return {
			workProblems: 0,
			needsSarge: 0,
			needsSargeUnknown: false,
			opsCrit: 0,
			opsFetched: false,
			opsUnknown: false,
			tabGroups: TAB_GROUPS,
		}
	},
	computed: {
		view() {
			return VIEWS[this.page] || Home
		},
	},
	created() {
		this.poller = new Poller()
		if (this.page !== 'work') {
			this.poller.add('work-problems', () => this.loadWorkProblems(), WORK_PROBLEM_POLL_MS)
		}
		if (this.page !== 'ops') {
			this.poller.add('ops-crit', () => this.loadOpsCrit(), WORK_PROBLEM_POLL_MS)
		}
		this.poller.start()
	},
	beforeDestroy() {
		if (this.poller) {
			this.poller.stop()
		}
	},
	methods: {
		url(route) {
			return generateUrl(`/apps/nc_tower/${route}`)
		},
		async loadWorkProblems() {
			try {
				const body = await fetchBoard()
				if (!this._isDestroyed) {
					const now = Date.now()
					this.workProblems = headerInfo(body, now).problemCount
					this.needsSarge = buildSections(body, now).needsSarge.length
					this.needsSargeUnknown = false
				}
			} catch (error) {
				if (!this._isDestroyed) {
					// Problems badge keeps its existing contract: a failed
					// poll hides the number. Needs Sarge must not pretend
					// the unread board had zero asks.
					this.workProblems = 0
					this.needsSarge = 0
					this.needsSargeUnknown = true
				}
			}
		},
		/**
		 * @param {?number} count Needs Sarge asks from the Work page board; null when the board could not be read
		 */
		onNeedsSargeCount(count) {
			this.needsSarge = count === null ? 0 : count
			this.needsSargeUnknown = count === null
		},
		/**
		 * @param {number} count CRIT attention rows from the Ops page verdict
		 */
		onOpsCritCount(count) {
			this.opsCrit = count
			this.opsFetched = true
			this.opsUnknown = false
		},
		/**
		 * CRIT attention items for the nav badge: the complete dataset the Ops
		 * page assesses, same verdict, snoozed CRIT still counts.
		 *
		 * @return {Promise<void>}
		 */
		async loadOpsCrit() {
			const { data, failed } = await fetchOpsAttention()
			if (this._isDestroyed) {
				return
			}
			this.opsCrit = opsCritCount(data)
			this.opsFetched = true
			this.opsUnknown = failed.length > 0 && this.opsCrit === 0
		},
	},
}
</script>

<style lang="scss">
#nc-tower-root {
	--nc-tower-gap: 12px;
	height: 100%;
	overflow: auto;
	color: var(--color-main-text);
	background: var(--color-main-background);
}

.nc-tower-skip {
	position: absolute;
	inset-inline-start: -9999px;

	&:focus {
		position: static;
		display: inline-block;
		padding: 8px;
	}
}

.nc-tower-nav {
	display: flex;
	align-items: center;
	gap: 16px;
	flex-wrap: wrap;
	padding: 10px 16px;
	border-bottom: 1px solid var(--color-border);
	position: sticky;
	top: 0;
	z-index: 10;
	background: var(--color-main-background);

	&__brand {
		display: flex;
		align-items: center;
		gap: 8px;
		font-weight: 700;
	}

	&__mark {
		color: var(--color-primary-element);
		font-size: 1.2em;
	}

	&__tabs {
		display: flex;
		gap: 4px;
		overflow-x: auto;
		flex: 1 1 auto;
	}

	/* Visual half of the tab groups (role="group" + aria-label carry the
	 * semantics): Operate | Infrastructure | Admin, separated by a border. */
	&__group {
		display: flex;
		align-items: center;
		gap: 4px;

		& + & {
			margin-inline-start: 8px;
			padding-inline-start: 12px;
			border-inline-start: 1px solid var(--color-border);
		}
	}

	&__group-label {
		margin-inline-end: 4px;
		font-size: 0.7em;
		font-weight: 600;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--color-text-maxcontrast);
		white-space: nowrap;
	}

	&__tab {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		padding: 8px 12px;
		border-radius: var(--border-radius-pill, 999px);
		text-decoration: none;
		color: var(--color-main-text);
		white-space: nowrap;
		min-height: 44px;

		&:hover { background: var(--color-background-hover); }

		&.is-active {
			background: var(--color-primary-element);
			color: var(--color-primary-element-text);
			font-weight: 600;
		}
	}

	&__badge,
	&__crit {
		display: inline-block;
		background: var(--color-error);
		color: #fff;
		border-radius: 999px;
		min-width: 18px;
		padding: 0 5px;
		font-size: 0.75em;
		font-weight: 700;
		line-height: 18px;
		text-align: center;
	}

	/* Distinct from the red problems badge on the same Work tab. */
	&__sarge {
		display: inline-block;
		background: var(--color-warning);
		color: var(--color-primary-element-text, #fff);
		border-radius: 999px;
		min-width: 18px;
		padding: 0 5px;
		font-size: 0.75em;
		font-weight: 700;
		line-height: 18px;
		text-align: center;
	}

	/* Unread feed. A number here would claim a count we do not have. */
	&__sarge--unknown,
	&__crit--unknown {
		min-width: 16px;
		padding: 0 4px;
		font-size: 0.7em;
		background: var(--color-background-dark);
		color: var(--color-main-text);
		border: 1px solid var(--color-border);
	}
}

.nc-tower-main {
	padding: 16px;
	max-width: 1400px;
	margin: 0 auto;
}

.nc-tower-view__lead {
	margin: 0 0 var(--nc-tower-gap);
	color: var(--color-text-maxcontrast);
}

.nc-tower-chips {
	display: flex;
	flex-wrap: wrap;
	gap: 6px;
	margin-bottom: 8px;
}

.nc-tower-chip {
	padding: 3px 10px;
	border-radius: var(--border-radius-pill, 999px);
	background: var(--color-background-dark);
	font-size: 0.85em;
	white-space: nowrap;
}

/* Status classes live here (global, unscoped) so every view and component
 * shares one definition. They were previously redeclared scoped per-file, so
 * e.g. Ops' NIC-link chips and System's status text silently rendered
 * unstyled — the class existed only in another component's scope. */
.nc-tower-chip--ok { background: var(--color-success); color: var(--color-primary-element-text); }
.nc-tower-chip--warn { background: var(--color-warning); color: var(--color-primary-element-text); }
.nc-tower-chip--crit { background: var(--color-error); color: var(--color-primary-element-text); }
.nc-tower-chip--active { outline: 2px solid var(--color-primary-element); }
.nc-tower-chip--clickable { cursor: pointer; }

.nc-tower-good { color: var(--color-success); }
.nc-tower-bad { color: var(--color-error); }
.nc-tower-warn { color: var(--color-warning); }

.nc-tower-actions-cell {
	display: flex;
	justify-content: flex-end;
	gap: 4px;
}

.nc-tower-muted {
	color: var(--color-text-maxcontrast);
	font-size: 0.9em;
}

@media (max-width: 720px) {
	.nc-tower-nav {
		&__brand { width: 100%; }
	}

	.nc-tower-main { padding: 12px 10px 40px; }
}

/* Phone: badges stay visible (they are the reason to look), the text group
 * labels go. The role="group" + aria-label pair carries the grouping for
 * screen readers either way. */
@media (max-width: 599px) {
	.nc-tower-nav__group-label { display: none; }

	.nc-tower-nav__badge,
	.nc-tower-nav__sarge,
	.nc-tower-nav__crit {
		display: inline-block;
	}
}
</style>
