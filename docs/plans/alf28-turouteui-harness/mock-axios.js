// Harness-only axios stand-in: every GET resolves to the mock board. No network.
import { board } from './mock-board.js'
const respond = () => Promise.resolve({ data: board(), status: 200 })
export default { get: respond, post: respond, defaults: { headers: { common: {} } }, interceptors: { request: { use() {} }, response: { use() {} } } }
