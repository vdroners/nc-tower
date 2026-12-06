<template>
	<button v-if="info"
		type="button"
		class="nc-tower-work-free-strip"
		:class="{ 'nc-tower-work-free-strip--phone': phone }"
		data-free-strip
		:title="info.reset && info.reset.clock ? 'Next reset ' + info.reset.clock : null"
		@click="$emit('open-free')">{{ text }}</button>
</template>

<script>
import { countdownText, freeStripInfo, resetRemaining } from '../../services/workNeeds.js'

/**
 * One tappable summary row. A native button, so Enter and Space also click.
 * The 1 s ticker is local and cleared on destroy (WT-6).
 */
export default {
	name: 'FreeRouteStrip',
	props: {
		board: { type: Object, default: null },
		phone: { type: Boolean, default: false },
	},
	data() {
		return { now: Date.now(), loadedMs: Date.now() }
	},
	computed: {
		info() {
			return freeStripInfo(this.board)
		},
		text() {
			const info = this.info
			const parts = []
			if (info.active != null) {
				parts.push(`${info.active} active`)
			}
			if (info.testing != null) {
				parts.push(`${info.testing} testing`)
			}
			if (info.timeout != null) {
				parts.push(`${info.timeout} in timeout`)
			}
			const left = resetRemaining(info.reset, this.now, this.loadedMs)
			if (left != null) {
				parts.push(`next reset ${countdownText(left)}${info.reset.provider ? ` (${info.reset.provider})` : ''}`)
			}
			if (info.top) {
				parts.push(`top: ${info.top}`)
			}
			return parts.length ? parts.join(' · ') : 'Free route'
		},
	},
	watch: {
		board() {
			this.loadedMs = Date.now()
		},
	},
	mounted() {
		this.timer = setInterval(() => {
			this.now = Date.now()
		}, 1000)
	},
	beforeDestroy() {
		clearInterval(this.timer)
		this.timer = null
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-work-free-strip {
	display: block;
	width: 100%;
	margin: 8px 0;
	padding: 8px 12px;
	text-align: start;
	cursor: pointer;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, 12px);
	background: var(--color-background-hover);
	color: var(--color-main-text);
	min-height: 44px;

	&--phone { white-space: normal; overflow-wrap: anywhere; }
}
</style>
