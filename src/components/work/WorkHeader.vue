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
	</div>
	<p v-else class="nc-tower-work-header nc-tower-work-header--compact" :class="levelClass">{{ phoneHeader }}</p>
</template>

<script>
import UsageBar from '../UsageBar.vue'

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
			return parts.join(' · ')
		},
	},
	methods: {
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
