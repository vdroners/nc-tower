// Re-takes pipeline.png from the SHIPPED DispatchBoard component.
// Copy to src/__tests__/zz_render_pipeline.spec.js, run
//   TFS16_OUT=/media/4TB/tmp/r16 npx --no-install vitest run src/__tests__/zz_render_pipeline.spec.js
// then: google-chrome --headless --window-size=1400,1060 --screenshot=pipeline.png file://$TFS16_OUT/pipeline.html
// Mock data only; no live board. Delete the copied spec afterwards.
import { it } from 'vitest'
import Vue from 'vue'
import fs from 'fs'
import DispatchBoard from '../components/work/DispatchBoard.vue'

const NOW = Date.parse('2026-12-15T20:00:00Z')
const sl = (id, column, step, extra = {}) => ({
	id, column, step: { name: step, label: step }, waiting: { kind: 'none', text: '' },
	priority: 'normal', branch: `feat/${id}`, free_rescue: null, ...extra,
})

it('renders the pipeline board to html', () => {
	const board = {
		dispatch: {
			read_at: Math.floor((NOW - 60 * 1000) / 1000),
			slices: [
				sl('wb-tfs16-gamma', 'queued', 'Queued', { queue_pos: { pos: 1, of: 3, lane: 'sonnet' }, free_rescue: { id: 'ftq-gamma', why: 'lane freed', at: '2026-12-15 11:00' } }),
				sl('wb-tfs17-delta', 'queued', 'Queued', { queue_pos: { pos: 2, of: 3, lane: 'sonnet' } }),
				sl('wb-tfs18-eta', 'building', 'Build r1'),
				sl('wb-tfs19-zeta', 'building', 'Build r1', { priority: 'front' }),
				sl('wb-tfs20-theta', 'review', 'Review r1', { waiting: { kind: 'gate', text: 'waiting on gate' } }),
				sl('wb-tfs21-iota', 'fix', 'Fix r2'),
				sl('wb-tfs22-kappa', 'merging', 'Land', { land: { state: 'merging' } }),
				sl('wb-tfs23-lambda', 'landed', 'Done', { land: { state: 'landed' } }),
				sl('wb-tfs24-mu', 'held', 'Fix r3', { waiting: { kind: 'hold_manual', text: 'parked for review' }, free_rescue: { id: 'ftq-mu', why: 'lane freed', at: '2026-12-15 10:00' } }),
			],
			needs_sarge: {
				read: true,
				items: [{ kind: 'hold', slice: 'wb-tfs24-mu', detail: 'held for Sarge', since: '2026-12-15 10:00:00' }],
			},
			landed: {
				read: true,
				items: [{ slice: 'wb-tfs23-lambda', outcome: 'landed', branch: 'feat/wb-tfs23-lambda', ts: '2026-12-15 09:00:00' }],
			},
			alerts: { read: true, items: [
				{ id: 'al1', kind: 'gate_fail', severity: 'warn', slice: 'wb-tfs21-iota', ts: '2026-12-15T18:00:00Z', text: 'gate failed on lint' },
				{ id: 'al2', kind: 'stalled', severity: 'warn', slice: 'wb-tfs18-eta', ts: '2026-12-13T09:00:00Z', text: 'no progress 3h' },
			] },
		},
	}
	// Pin the clock only for the shot; Date.now is what the component uses when no nowMs prop is given.
	const realNow = Date.now
	Date.now = () => NOW
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(DispatchBoard, { props: { board } }) }).$mount(el)
	Date.now = realNow
	const css = Array.from(document.querySelectorAll('style')).map((s) => s.textContent).join('\n')
	const html = `<!doctype html><meta charset="utf-8"><style>
:root{--color-border:#ddd;--color-text-maxcontrast:#6b6b6b;--color-main-background:#fff;--color-background-hover:#f5f5f5;--color-primary-element:#0082c9;--color-primary-element-text:#fff;--border-radius-large:10px;--border-radius:4px}
body{font:14px system-ui,sans-serif;margin:16px;background:#fff;color:#222}
.nc-tower-chip{display:inline-block;padding:1px 8px;border-radius:10px;background:#e8e8e8;font-size:12px}
.nc-tower-muted{color:#6b6b6b}
${css}</style>${vm.$el.outerHTML}`
	fs.writeFileSync(`${process.env.TFS16_OUT}/pipeline.html`, html)
})
