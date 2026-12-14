<template>
	<div v-if="!phone" class="nc-tower-work-header" :class="levelClass" :data-level="claudeStale || header.hasClaudeProfiles ? null : header.claude.level">
			<span class="nc-tower-work-slots">Slots {{ header.slotsText }}</span>
			<template v-if="!header.hasClaudeProfiles">
				<span class="nc-tower-work-meter">
					<span>Claude 5 h</span>
					<UsageBar v-if="!claudeStale && fiveHourPercent != null" :percent="fiveHourPercent" :warn="85" :crit="98" />
					<span v-else>—</span>
				</span>
				<span class="nc-tower-work-meter">
					<span>weekly</span>
					<UsageBar v-if="!claudeStale && weeklyPercent != null" :percent="weeklyPercent" :warn="85" :crit="98" />
					<span v-else>—</span>
				</span>
				<span v-if="usageAgeText" class="nc-tower-work-usage-age">{{ usageAgeText }}</span>
				<span class="nc-tower-work-reset">resets {{ header.claude.resetText }}</span>
				<span v-if="claudeStale" class="nc-tower-muted">Stale</span>
			</template>
			<span v-for="detail in header.slotDetails" :key="detail" class="nc-tower-chip">{{ detail }}</span>
			<span class="nc-tower-work-age">data {{ ageLabel }}</span>
			<span v-for="(chip, index) in header.queueChips" :key="'queue-' + index" class="nc-tower-chip">{{ chip }}</span>
			<span v-if="freePanel.show" class="nc-tower-chip">{{ freePanel.freeLine }}</span>
			<span v-if="freePanel.show" class="nc-tower-chip">{{ freePanel.orText }}</span>
			<template v-if="routeStrip.show">
				<div v-for="(seg, index) in routeStrip.segments"
					:key="'route-' + seg.id + '-' + index"
					class="nc-tower-chip nc-tower-route-chip"
					:class="routeChipClass(seg)"
					data-route-strip
					:data-route-id="seg.id"
					:data-route-state="seg.state"
					:data-route-stale="seg.stale ? 'true' : 'false'"
					:title="seg.title || undefined">
					<span class="nc-tower-route-chip__text">{{ seg.text }}</span>
					<UsageBar v-if="seg.percent != null" :percent="seg.percent" :warn="seg.warn" :crit="seg.crit" />
					<span v-if="seg.cost" class="nc-tower-route-chip__cost" data-route-cost>{{ seg.cost }}</span>
				</div>
			</template>
	</div>
	<p v-else
		class="nc-tower-work-header nc-tower-work-header--compact"
		:class="levelClass"
		:data-route-line="routeStrip.show ? routeStrip.phoneLine : undefined">{{ phoneHeader }}</p>
</template>

<script>
import UsageBar from '../UsageBar.vue'
import { routeStripModel } from '../../services/workRoutes.js'

export default {
	name: 'WorkHeader',
	components: { UsageBar },
	props: {
		phone: {
			type: Boolean,
			default: false,
		},
		header: {
			type: Object,
			required: true,
		},
		freePanel: {
			type: Object,
			required: true,
		},
		/**
		 * Optional override. Null (the default) reads `header.routes`, which
		 * headerInfo copies from `board.routes`. An array, even empty, wins.
		 */
		routes: {
			default: null,
			validator(value) {
				return value == null || Array.isArray(value)
			},
		},
	},
	computed: {
		levelClass() {
			const level = this.claudeStale || this.header.hasClaudeProfiles ? null : this.header.claude.level
			return level ? `nc-tower-work-level--${level}` : 'nc-tower-work-level--none'
		},
		claudeStale() {
			return this.header.stale || this.header.claude.stale === true
		},
		fiveHourPercent() {
			return this.fractionPercent(this.header.claude.fiveHour)
		},
		weeklyPercent() {
			return this.fractionPercent(this.header.claude.sevenDay)
		},
		usageAgeText() {
			const claude = this.header && this.header.claude
			const text = claude && typeof claude.ageText === 'string' ? claude.ageText.trim() : ''
			if (!text || text === '—') {
				return ''
			}
			return text
		},
		ageLabel() {
			if (this.header.dataAgeS == null) {
				return '—'
			}
			return `${this.header.dataAgeS} s old`
		},
		/**
		 * Route list for the strip. Missing, unreadable, or empty stays hidden.
		 * Never a zero-count placeholder.
		 */
		routeSource() {
			if (Array.isArray(this.routes)) {
				return this.routes
			}
			const fromHeader = this.header && this.header.routes
			return Array.isArray(fromHeader) ? fromHeader : null
		},
		routeStrip() {
			return routeStripModel(this.routeSource)
		},
		phoneHeader() {
			const weekly = this.weeklyPercent == null ? '—' : `${Math.round(this.weeklyPercent)}%`
			const parts = [`Slots ${this.header.slotsText}`, ...(this.header.slotDetails || [])]
			if (!this.header.hasClaudeProfiles) {
				parts.push(`Claude wk ${this.claudeStale ? 'stale' : weekly}`)
			}
			parts.push(`${this.header.problemCount} problems`)
			if (this.freePanel.show) {
				parts.push(this.freePanel.freeLine)
			}
			if (this.routeStrip.show && this.routeStrip.phoneLine) {
				parts.push(this.routeStrip.phoneLine)
			}
			return parts.join(' · ')
		},
	},
	methods: {
		/**
		 * Chip colour follows the route state. Stale is never the ok chip.
		 *
		 * @param {{state: string, stale: boolean}} seg
		 * @return {string}
		 */
		routeChipClass(seg) {
			if (seg.state === 'crit') {
				return 'nc-tower-chip--crit'
			}
			if (seg.stale || seg.state === 'warn' || seg.state === 'paused') {
				return 'nc-tower-chip--warn'
			}
			if (seg.state === 'ok') {
				return 'nc-tower-chip--ok'
			}
			return ''
		},
		/**
		 * @param {number|null} value fraction 0..1
		 * @return {number|null} 0..100
		 */
		fractionPercent(value) {
			return Number.isFinite(value) ? Math.max(0, Math.min(100, value * 100)) : null
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-route-chip {
	display: inline-flex;
	align-items: center;
	gap: 8px;
	max-width: 100%;
}
</style>
