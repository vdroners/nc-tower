<template>
	<div class="nc-tower-work-status" :class="{ 'nc-tower-work-status--phone': phone }">
		<span class="nc-tower-work-verdict-pill"
			role="status"
			:class="'nc-tower-work-verdict-pill--' + verdict.level"
			:data-verdict="verdict.level">{{ verdict.label }}</span>
	</div>
</template>

<script>
export default {
	name: 'WorkStatusBar',
	props: {
		verdict: { type: Object, required: true },
		phone: { type: Boolean, default: false },
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-work-status {
	position: sticky;
	top: 0;
	z-index: 5;
	padding: 6px 0;
	background: var(--color-main-background);
}

.nc-tower-work-verdict-pill {
	display: inline-block;
	padding: 4px 14px;
	border-radius: var(--border-radius-pill, 999px);
	font-weight: 700;
	color: var(--color-primary-element-text);
	background: var(--color-success);

	&--attention { background: var(--color-warning); }
	&--blocked { background: var(--color-error); }
}
</style>
