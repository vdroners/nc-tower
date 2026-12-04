<template>
	<div class="nc-tower-freeroute" data-tab="free">
		<p v-if="!panel.show" class="nc-tower-freeroute__empty" data-testid="freeroute-empty">Not reported yet</p>
		<template v-else>
			<!-- WP-U5b mounts the cascade ladder here; this slot stays empty in U5. -->
			<div class="nc-tower-freeroute__ladder" data-ladder></div>

			<p class="nc-tower-freeroute__or">
				<span class="nc-tower-chip">{{ panel.orText }}</span>
			</p>

			<section v-if="panel.hasTiers" class="nc-tower-freeroute__tiers" aria-label="Tier ranking">
				<h4 class="nc-tower-freeroute__heading">Tier ranking</h4>
				<table class="nc-tower-freeroute-table">
					<thead>
						<tr>
							<th scope="col">Rank</th>
							<th scope="col">Lane</th>
							<th scope="col">Model</th>
							<th scope="col">Rate (last 10)</th>
							<th scope="col">Status</th>
						</tr>
					</thead>
					<tbody>
						<tr v-for="tier in panel.visibleTiers" :key="tier.lane" :data-lane="tier.lane">
							<td class="nc-tower-freeroute-table__rank">{{ tier.rank }}</td>
							<td>{{ tier.lane }}</td>
							<td>{{ tier.model }}</td>
							<td>{{ tier.rate }}</td>
							<td>
								<span class="nc-tower-chip" :data-status="tier.statusKey"
									:class="{ 'nc-tower-chip--warn': tier.statusKey === 'timeout' || tier.statusKey === 'probation' }">
									{{ tier.status }}</span>
								<span v-if="tier.probePending" class="nc-tower-chip nc-tower-freeroute-testing__probe" data-probe="pending">probe pending</span>
							</td>
						</tr>
						<tr v-if="panel.disabledCount > 0">
							<td colspan="5">
								<button type="button" class="nc-tower-freeroute__disabled-toggle"
									:aria-expanded="String(showDisabled)"
									:data-count="panel.disabledCount"
									@click="showDisabled = !showDisabled">
									{{ panel.disabledCount }} disabled<template v-if="!showDisabled"> — show</template><template v-else> — hide</template>
								</button>
							</td>
						</tr>
						<template v-if="showDisabled">
							<tr v-for="tier in panel.disabledTiers" :key="tier.lane" class="nc-tower-freeroute-table__disabled" :data-lane="tier.lane">
								<td class="nc-tower-freeroute-table__rank">{{ tier.rank }}</td>
								<td>{{ tier.lane }}</td>
								<td>{{ tier.model }}</td>
								<td>{{ tier.rate }}</td>
								<td><span class="nc-tower-chip" data-status="disabled">disabled</span></td>
							</tr>
						</template>
					</tbody>
				</table>
			</section>
			<p v-else class="nc-tower-freeroute__empty" data-testid="tiers-missing">Tier ranking: Not reported yet</p>

			<TestingProgress v-if="panel.hasTesting" :freetier="freetier" />

			<section v-if="panel.resets.length" class="nc-tower-freeroute__resets" aria-label="Resets">
				<h4 class="nc-tower-freeroute__heading">Resets</h4>
				<ul class="nc-tower-freeroute__reset-list">
					<li v-for="row in panel.resets" :key="row.key" class="nc-tower-freeroute__reset" :data-provider="row.label">
						<span class="nc-tower-freeroute__reset-label">{{ row.label }}<template v-if="row.kind"> · {{ row.kind }}</template></span>
						<span class="nc-tower-freeroute__reset-count" aria-live="polite">{{ countdown(row) }}</span>
					</li>
				</ul>
			</section>

			<section v-if="panel.cascade.length" class="nc-tower-freeroute__cascade" aria-label="Cascade events">
				<h4 class="nc-tower-freeroute__heading">Cascade log</h4>
				<ul class="nc-tower-freeroute__log">
					<li v-for="row in panel.cascade" :key="row.key">{{ row.text }}</li>
				</ul>
			</section>

			<section v-if="panel.automerge.length" class="nc-tower-freeroute__automerge" aria-label="Auto-merge feed">
				<h4 class="nc-tower-freeroute__heading">Auto-merge feed</h4>
				<ul class="nc-tower-freeroute__log">
					<li v-for="row in panel.automerge" :key="row.id + row.at">{{ row.text }}</li>
				</ul>
			</section>

			<p v-if="panel.catalog" class="nc-tower-freeroute__catalog" data-testid="catalog">
				catalog: +{{ panel.catalog.newCount }} new, <span class="nc-tower-warn">{{ panel.catalog.deadCount }} dead</span>,
				<span class="nc-tower-muted">{{ panel.catalog.disabledCount }} disabled</span>, {{ panel.catalog.proposedCount }} proposed<template v-if="catalogAge"> · age {{ catalogAge }}</template>
			</p>
		</template>
	</div>
</template>

<script>
import { countdownText, freeRoutePanel, spanText } from '../../services/workFreeRoute.js'
import TestingProgress from './TestingProgress.vue'

/**
 * Detail view, Free route tab (WP-U5). Everything around the cascade ladder:
 * the tier ranking table with disabled lanes collapsed, per-model testing
 * progress, reset countdowns, the cascade event log (the drawing is U5b),
 * the auto-merge feed, and the catalog / OR quota line. Read-only; it never
 * polls on its own — the page refreshes the board it is handed.
 *
 * The empty `data-ladder` region is the named mount point WP-U5b fills; this
 * tab renders cleanly with it empty.
 */
export default {
	name: 'FreeRouteTab',
	components: { TestingProgress },
	props: {
		board: {
			type: Object,
			default: null,
		},
	},
	data() {
		return {
			showDisabled: false,
			nowMs: 0,
			ticker: null,
		}
	},
	computed: {
		/**
		 * @return {object} whole-tab view-model
		 */
		panel() {
			return freeRoutePanel(this.board)
		},
		/**
		 * @return {object|null} the raw freetier block for TestingProgress
		 */
		freetier() {
			const board = this.board
			if (!board || typeof board !== 'object') {
				return null
			}
			const direct = board.freetier !== undefined
				? board.freetier
				: (board.data && typeof board.data === 'object' ? board.data.freetier : null)
			return direct && typeof direct === 'object' && !Array.isArray(direct) ? direct : null
		},
		/**
		 * @return {string} catalog age text, '' when unknown
		 */
		catalogAge() {
			const ageS = this.panel.catalog && this.panel.catalog.ageS
			return ageS == null ? '' : spanText(ageS)
		},
	},
	mounted() {
		this.nowMs = Date.now()
		// 1 s ticker, local to the tab, cleaned up on destroy (WT-6).
		this.ticker = setInterval(() => {
			this.nowMs = Date.now()
		}, 1000)
	},
	beforeDestroy() {
		if (this.ticker) {
			clearInterval(this.ticker)
			this.ticker = null
		}
	},
	methods: {
		spanText,
		/**
		 * Countdown label for one reset row. Server-derived rows count down
		 * from `until`; legacy cooldown rows only carry a board-time
		 * `remaining_s` and show as a static span.
		 *
		 * @param {object} row reset row from the view-model
		 * @return {string}
		 */
		countdown(row) {
			if (row.untilMs != null) {
				return countdownText((row.untilMs - this.nowMs) / 1000)
			}
			return countdownText(row.remainingS == null ? null : row.remainingS - this.elapsedS())
		},
		/**
		 * Seconds since the tab mounted, for cooldown rows that carry only a
		 * board-time remaining.
		 *
		 * @return {number}
		 */
		elapsedS() {
			return this.nowMs ? Math.max(0, Math.floor((this.nowMs - this.mountedAtMs) / 1000)) : 0
		},
	},
	created() {
		this.mountedAtMs = Date.now()
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-freeroute {
	display: flex;
	flex-direction: column;
	gap: 12px;
}

.nc-tower-freeroute__empty {
	margin: 0;
	color: var(--color-text-maxcontrast);
}

.nc-tower-freeroute__heading {
	margin: 0 0 6px;
	font-size: 0.95em;
	color: var(--color-text-maxcontrast);
}

.nc-tower-freeroute__or {
	margin: 0;
}

.nc-tower-freeroute-table {
	width: 100%;
	font-size: 0.85em;
	border-collapse: collapse;

	th,
	td {
		text-align: left;
		padding: 4px 8px 4px 0;
		font-variant-numeric: tabular-nums;
	}

	thead th {
		color: var(--color-text-maxcontrast);
		font-weight: normal;
	}

	&__rank {
		font-variant-numeric: tabular-nums;
	}

	&__disabled td {
		color: var(--color-text-maxcontrast);
	}
}

.nc-tower-freeroute__disabled-toggle {
	padding: 2px 8px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-pill, 999px);
	background: var(--color-background-dark);
	color: var(--color-main-text);
	cursor: pointer;
}

.nc-tower-freeroute-testing {
	&__list {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	&__row {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px 10px;
		font-size: 0.85em;
		padding: 4px 0;
		border-top: 1px solid var(--color-border);
	}

	&__model {
		font-weight: 600;
		overflow-wrap: anywhere;
	}

	&__progress,
	&__passfail {
		font-variant-numeric: tabular-nums;
	}

	&__distance {
		color: var(--color-text-maxcontrast);
	}

	&__timeout {
		color: var(--color-warning);
	}

	&__probe {
		background: var(--color-warning);
		color: var(--color-primary-element-text);
	}
}

.nc-tower-freeroute__reset-list {
	list-style: none;
	margin: 0;
	padding: 0;
	display: flex;
	flex-wrap: wrap;
	gap: 4px 16px;
	font-size: 0.85em;
}

.nc-tower-freeroute__reset {
	display: inline-flex;
	flex-wrap: wrap;
	gap: 4px 8px;
}

.nc-tower-freeroute__reset-count {
	font-variant-numeric: tabular-nums;
}

.nc-tower-freeroute__log {
	list-style: none;
	margin: 0;
	padding: 0;
	font-size: 0.85em;

	li {
		padding: 3px 0;
		border-top: 1px solid var(--color-border);
		overflow-wrap: anywhere;
	}
}

.nc-tower-freeroute__catalog {
	margin: 0;
	font-size: 0.85em;
}
</style>
