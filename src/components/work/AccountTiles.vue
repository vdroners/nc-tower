<template>
	<section class="nc-tower-accounts" aria-label="Accounts">
		<h2 class="nc-tower-accounts__heading">Accounts</h2>
		<p v-if="!model.any" class="nc-tower-muted nc-tower-accounts__empty">Accounts: not reported yet</p>
		<div v-else
			class="nc-tower-accounts__grid"
			:data-columns="columns"
			:style="{ gridTemplateColumns: 'repeat(' + columns + ', minmax(0, 1fr))' }">
			<article v-for="tile in model.tiles" :key="tile.id" class="nc-tower-account-tile" :data-account="tile.id">
				<header class="nc-tower-account-tile__head">
					<span class="nc-tower-account-tile__dot" :data-state="tile.state"><SeverityDot :level="tile.level" /></span>
					<strong>{{ tile.label }}</strong>
					<span v-if="tile.plan" class="nc-tower-muted" data-plan>{{ tile.plan }}</span>
				</header>
				<p class="nc-tower-account-tile__running" data-fact="concurrency">Running {{ tile.concurrencyText }}</p>
				<div v-for="w in tile.windows" :key="w.label" class="nc-tower-account-tile__window" data-window>
					<span>{{ w.label }}</span>
					<UsageBar v-if="!w.stale && w.percent != null" :percent="w.percent" :warn="85" :crit="98" />
					<span v-else class="nc-tower-muted">{{ w.pctText }}{{ w.stale && w.percent != null ? ' (old)' : '' }}</span>
					<span v-if="w.resetText" class="nc-tower-muted">resets {{ w.resetText }}</span>
				</div>
				<p class="nc-tower-account-tile__figures" data-fact="usage">
					Used {{ tile.figures.percentText }} · Jobs {{ tile.figures.jobsText }} · Tokens {{ tile.figures.tokensText }}
				</p>
				<p v-if="tile.note" class="nc-tower-muted nc-tower-account-tile__figures" data-note>
					{{ tile.note }}
				</p>
				<p class="nc-tower-account-tile__figures" data-fact="cost">
					Today {{ tile.figures.todayText }} · Week {{ tile.figures.weekText }}{{ tile.figures.overageUsdText ? " · Overage " + tile.figures.overageUsdText : "" }}
				</p>
				<p v-if="tile.figures.estimateText" class="nc-tower-muted nc-tower-account-tile__figures" data-fact="estimate">
					API-equivalent estimate: {{ tile.figures.estimateText }} (estimate)
				</p>
				<p v-if="tile.overage" class="nc-tower-account-tile__overage" :data-overage="tile.overage.state || 'unknown'">
					<span class="nc-tower-chip">{{ tile.overage.text }}</span>
					<span v-if="tile.overage.untilText" class="nc-tower-muted">until {{ tile.overage.untilText }}</span>
					<span v-if="tile.overage.countdownText" class="nc-tower-muted">{{ tile.overage.countdownText }}</span>
				</p>
			</article>
		</div>
	</section>
</template>

<script>
import { accountTiles } from '../../services/workAccounts.js'
import SeverityDot from '../SeverityDot.vue'
import UsageBar from '../UsageBar.vue'

/**
 * Simple view Accounts tiles: three columns on desktop, one on a phone. Read-only; the board carries no overage
 * approval verb yet, so there are no approve or revoke buttons.
 */
export default {
	name: 'AccountTiles',
	components: { SeverityDot, UsageBar },
	props: {
		board: { type: Object, default: null },
		stale: { type: Boolean, default: false },
		phone: { type: Boolean, default: false },
		/** Epoch ms; null means the time the board is rendered. */
		now: { type: Number, default: null },
	},
	computed: {
		model() {
			return accountTiles(this.board, this.stale, this.now ?? Date.now())
		},
		columns() {
			return this.phone ? 1 : 3
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-accounts__grid {
	display: grid;
	gap: 10px;
	margin-bottom: 12px;
}

.nc-tower-account-tile {
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large);
	padding: 8px 10px;
	font-size: 0.9em;
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
	overflow-wrap: anywhere;

	&__head {
		display: flex;
		gap: 8px;
		align-items: center;
	}

	&__running,
	&__figures,
	&__overage {
		margin: 0;
	}

	&__window {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 4px 8px;
	}
}
</style>
