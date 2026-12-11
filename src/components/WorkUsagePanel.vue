<template>
	<div class="nc-tower-work-usage" :class="{ 'nc-tower-work-usage--empty': !panel.any }">
		<h3 class="nc-tower-work-usage__title">Usage</h3>

		<div v-if="panel.profiles.length" class="nc-tower-work-usage__strip">
			<div v-for="profile in panel.profiles" :key="profile.id"
				class="nc-tower-work-profile" :data-profile="profile.id">
				<strong>Claude {{ profile.id }}</strong>
				<span v-if="profile.state" class="nc-tower-muted">{{ profile.state }}</span>
				<span v-if="profile.age != null" class="nc-tower-muted">Read {{ profile.age }} min ago</span>
				<span v-if="profile.holdUntil">Hold until {{ profile.holdUntil }}</span>
				<div v-for="window in profile.windows" :key="window.label" class="nc-tower-work-profile__window">
					<span>{{ window.label }}</span>
					<UsageBar v-if="!profile.state && window.percent != null" :percent="window.percent" :warn="85" :crit="98" />
					<span v-else>{{ window.percent == null ? '—' : Math.round(window.percent * 10) / 10 + '%' }}</span>
					<span class="nc-tower-muted">resets {{ window.reset || '—' }}</span>
				</div>
			</div>
		</div>

		<div v-if="panel.pools.length" class="nc-tower-work-usage__strip">
			<span v-for="pool in panel.pools" :key="pool.id" class="nc-tower-chip">{{ pool.text }}</span>
		</div>

		<div v-if="panel.hasProviders" class="nc-tower-work-usage__strip">
			<div v-for="provider in panel.providers"
				:key="provider.id"
				class="nc-tower-work-provider"
				:data-provider="provider.id"
				:data-state="provider.state">
				<SeverityDot :level="provider.level" />
				<span class="nc-tower-work-provider__id">{{ provider.label }}</span>
				<span class="nc-tower-work-provider__runs">{{ provider.runsText }}</span>
				<span v-if="provider.rateLimitsText" class="nc-tower-work-provider__detail">{{ provider.rateLimitsText }}</span>
				<span v-if="provider.timeoutsText" class="nc-tower-work-provider__detail">{{ provider.timeoutsText }}</span>
				<span v-if="provider.emptyRepliesText" class="nc-tower-work-provider__detail">{{ provider.emptyRepliesText }}</span>
				<span class="nc-tower-work-provider__success">{{ provider.lastSuccessText }}</span>
				<span v-if="provider.state === 'stale'" class="nc-tower-muted">Stale</span>
				<span v-if="provider.blockedReason" class="nc-tower-work-provider__backoff">Blocked · {{ provider.blockedReason }}</span>
				<span v-else-if="provider.backoffText" class="nc-tower-work-provider__backoff">{{ provider.backoffText }}</span>
				<span v-if="provider.resetText" class="nc-tower-work-provider__detail">resets {{ provider.resetText }}</span>
			</div>
		</div>
		<p v-else class="nc-tower-muted">No provider health on this board</p>

		<div v-if="panel.hasLedger" class="nc-tower-work-usage__ledger">
			<span class="nc-tower-work-usage__fact">Today {{ panel.ledger.todayText }}</span>
			<span class="nc-tower-work-usage__fact">This week {{ panel.ledger.weekText }}</span>
			<span v-if="panel.ledger.partial"
				class="nc-tower-work-usage__fact nc-tower-work-usage__fact--partial">Saved: partial (token totals incomplete)</span>
			<span v-else class="nc-tower-work-usage__fact">Saved {{ panel.ledger.savedText }}</span>
			<span class="nc-tower-work-usage__basis">basis: {{ panel.ledger.basisText }}</span>
		</div>

		<ul v-if="phone && panel.hasSlices" class="nc-tower-work-usage__cards">
			<li v-for="slice in panel.slices" :key="slice.id" :data-slice="slice.id">
				<span class="nc-tower-work-usage__slice">{{ slice.title }}</span>
				<span>$ to merge {{ slice.toMergeText }}</span>
				<span v-if="slice.effortText">{{ slice.effortText }}</span>
				<span>$ per passed item {{ slice.perPassedText }}</span>
				<span>$ total {{ slice.costText }}</span>
			</li>
			<li>
				<span>All slices</span>
				<span>$ to merge {{ panel.toMergeTotalText }}</span>
			</li>
		</ul>
		<div v-else-if="panel.hasSlices" class="nc-tower-work-usage__slices">
			<table class="nc-tower-work-usage__table">
				<thead>
					<tr>
						<th scope="col">Slice</th>
						<th scope="col">$ to merge</th>
						<th scope="col">$ per passed item</th>
						<th scope="col">$ total</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="slice in panel.slices" :key="slice.id" :data-slice="slice.id">
						<td class="nc-tower-work-usage__slice">{{ slice.title }}</td>
						<td>
							<span>{{ slice.toMergeText }}</span>
							<span v-if="slice.effortText" class="nc-tower-work-usage__effort">{{ slice.effortText }}</span>
						</td>
						<td>{{ slice.perPassedText }}</td>
						<td>{{ slice.costText }}</td>
					</tr>
				</tbody>
				<tfoot>
					<tr>
						<th scope="row">All slices</th>
						<td>{{ panel.toMergeTotalText }}</td>
						<td>—</td>
						<td>—</td>
					</tr>
				</tfoot>
			</table>
		</div>
		<p v-else class="nc-tower-muted">No per-slice cost data on this board</p>
	</div>
</template>

<script>
import { usagePanel } from '../services/workUsage.js'
import SeverityDot from './SeverityDot.vue'
import UsageBar from './UsageBar.vue'

/**
 * Work tab usage panel: provider health strip, the usage ledger, and the
 * per-slice cost roll-up. Every figure comes from the board the page already
 * fetched; nothing here polls, polls slower, or buttons a new command. A
 * missing field renders the em dash the view-model chose for it. The ledger
 * block is omitted when the board has no ledger, so that absence is not a
 * row of em dashes.
 */
export default {
	name: 'WorkUsagePanel',
	components: { SeverityDot, UsageBar },
	props: {
		board: {
			type: Object,
			default: null,
		},
		stale: {
			type: Boolean,
			default: false,
		},
		phone: {
			type: Boolean,
			default: false,
		},
	},
	computed: {
		panel() {
			return usagePanel(this.board, this.stale)
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-work-usage {
	display: flex;
	flex-direction: column;
	gap: 10px;
	margin-bottom: 12px;
}

.nc-tower-work-usage__title {
	margin: 0;
	font-size: 0.95em;
	color: var(--color-text-maxcontrast);
}

.nc-tower-work-usage__strip {
	display: flex;
	flex-wrap: wrap;
	gap: 6px 16px;
}

.nc-tower-work-profile {
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large);
	padding: 6px 10px;
	font-size: 0.9em;
	overflow-wrap: anywhere;
	max-width: 100%;

	&__window {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 4px 8px;
	}
}

.nc-tower-work-provider {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	overflow-wrap: anywhere;
	font-size: 0.85em;

	&__id {
		font-weight: 600;
	}

	&__detail,
	&__success {
		color: var(--color-text-maxcontrast);
	}

	&__backoff {
		color: var(--color-warning);
	}
}

.nc-tower-work-usage__ledger {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 16px;
	font-size: 0.85em;
}

.nc-tower-work-usage__fact {
	font-variant-numeric: tabular-nums;

	&--partial {
		color: var(--color-warning);
	}
}

.nc-tower-work-usage__basis {
	color: var(--color-text-maxcontrast);
}

.nc-tower-work-usage__table {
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

	tfoot th {
		font-weight: 600;
	}
}

.nc-tower-work-usage__slice {
	max-width: 24em;
}

.nc-tower-work-usage__effort {
	display: block;
	color: var(--color-text-maxcontrast);
}

.nc-tower-work-usage__cards {
	list-style: none;
	margin: 0;
	padding: 0;

	li {
		display: flex;
		flex-direction: column;
		gap: 2px;
		padding: 8px 0;
		border-top: 1px solid var(--color-border);
		font-size: 0.85em;
	}
}
</style>