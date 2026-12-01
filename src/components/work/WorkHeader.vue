<template>
	<component :is="phone ? 'p' : 'div'"
		class="nc-tower-work-header"
		:class="[levelClass, { 'nc-tower-work-header--compact': phone }]"
		:data-level="phone ? null : header.claude.level">
		<template v-if="!phone">
			<span class="nc-tower-work-slots">Slots {{ header.slotsText }}</span>
			<span class="nc-tower-work-meter">
				<span>Claude 5 h</span>
				<UsageBar :percent="fiveHourPercent" :warn="85" :crit="98" />
			</span>
			<span class="nc-tower-work-meter">
				<span>weekly</span>
				<UsageBar :percent="weeklyPercent" :warn="85" :crit="98" />
			</span>
			<span v-if="usageAgeText" class="nc-tower-work-usage-age">{{ usageAgeText }}</span>
			<span class="nc-tower-work-reset">resets {{ header.claude.resetText }}</span>
			<span class="nc-tower-work-age">data {{ ageLabel }}</span>
			<span v-for="(chip, index) in header.queueChips" :key="'queue-' + index" class="nc-tower-chip">{{ chip }}</span>
			<span v-if="freePanel.show" class="nc-tower-chip">{{ freePanel.freeLine }}</span>
			<span v-if="freePanel.show" class="nc-tower-chip">{{ freePanel.orText }}</span>
		</template>
		<template v-else>{{ phoneHeader }}</template>
	</component>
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
			const level = this.header.claude.level
			return level ? `nc-tower-work-level--${level}` : 'nc-tower-work-level--none'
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
			const weekly = this.header.claude.sevenDay == null
				? '—'
				: `${Math.round(this.header.claude.sevenDay * 100)}%`
			const base = `Slots ${this.header.slotsText} · Claude wk ${weekly} · ${this.header.problemCount} problems`
			if (!this.freePanel.show) {
				return base
			}
			return `${base} · ${this.freePanel.freeLine}`
		},
	},
	methods: {
		/**
		 * @param {number|null} value fraction 0..1
		 * @return {number} 0..100
		 */
		fractionPercent(value) {
			const n = Number(value)
			if (!Number.isFinite(n)) {
				return 0
			}
			return Math.max(0, Math.min(100, n * 100))
		},
	},
}
</script>
