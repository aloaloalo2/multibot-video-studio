// 29 November 2026, frame 81 of the monopole film: «1 km de rocha… пригають». A size or a place rounded to a whole pixel
// moves in steps; the runtime drops that rounding before the code runs, and keeps the rounding of shown numbers.
const test = require('node:test'), assert = require('node:assert');
global.window = global; require('../motion-code.js');
const unrounded = window.MotionCode.unrounded;
test('rounding goes from font sizes and places, not from the text shown', () => {
  const code = 'ctx.font = `800 ${Math.round(84 * s)}px Inter`;\n'
    + 'ctx.fillText(String(Math.round(n)), Math.round(x), y);\n'
    + 'ctx.translate(Math.round(M.x), Math.floor(M.y - 18 * (1 - a)));\n'
    + 'ctx.drawImage(img, Math.ceil(p.x), 10, w, h); label(Math.round(v));';
  assert.strictEqual(unrounded(code),
    'ctx.font = `800 ${(84 * s)}px Inter`;\n'
    + 'ctx.fillText(String(Math.round(n)), (x), y);\n'
    + 'ctx.translate((M.x), (M.y - 18 * (1 - a)));\n'
    + 'ctx.drawImage(img, (p.x), 10, w, h); label(Math.round(v));');
  assert.strictEqual(unrounded('const k = Math.round(t * 10);'), 'const k = Math.round(t * 10);');
});
