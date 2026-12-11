import board from './board.json'
const mk = (data) => Promise.resolve({ status: 200, data })
export default { get: () => mk(board), post: () => mk({ ok: true }), defaults: {} }
