// Mock data only. Route dicts copied from src/__tests__/alf28RouteStrip.spec.js sampleRoutes().
import { board as base } from '../../../src/__tests__/workUsageFixtures.js'
const routes = [
	{ id: 'supergrok', label: 'SuperGrok', kind: 'paid', state: 'ok', used_text: '3', limit_text: '20', stale: false, cost_text: 'CLI-reported, $12.50 today, $40.00 wk, 4 runs' },
	{ id: 'cursor', label: 'Cursor', kind: 'paid', state: 'warn', used_text: '40%', limit_text: '80% cap', stale: true, reason: 'reading older than its window', as_of_text: 'as of Wed 2 Dec 1 PM PT (stale)', cost_text: 'CLI-reported, unknown runs' },
	{ id: 'claude', label: 'Claude', kind: 'paid', state: 'paused', reason: 'paused until Thu 3 Dec 4 AM PT', used_text: 'unknown', limit_text: 'unknown', stale: false },
	{ id: 'openrouter', label: 'OR', kind: 'free', state: 'ok', used_text: '800/1000 left', limit_text: '1000', stale: false },
	{ id: 'gemini', label: 'Gemini', kind: 'free', state: 'ok', used_text: '4 today', limit_text: 'unknown', stale: false },
	{ id: 'nvidia', label: 'Nvidia', kind: 'free', state: 'unknown', used_text: '0', limit_text: '0', stale: false, reason: 'no lanes for provider' },
]
export function board() {
	const b = base()
	if (!window.__NO_ROUTES__) b.routes = routes
	return b
}
