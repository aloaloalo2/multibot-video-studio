// A client's Mac said «VideoKey Studio пошкоджено» (5 December 2026): with no signing identity electron-builder left the
// bundle with Electron's own linker signature, which seals no resources, and Gatekeeper calls such a downloaded app
// damaged, with no way to open it. Signed ad hoc as a whole, the app is only «from an unidentified developer», which the
// client opens once through System Settings → Privacy & Security → «Open Anyway». A Developer ID with notarization
// removes even that step.
const { execFileSync } = require('child_process');
const path = require('path');

exports.default = async function adhocSign(context) {
  if (context.electronPlatformName !== 'darwin') return;
  const app = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`);
  execFileSync('/usr/bin/codesign', ['--force', '--deep', '--sign', '-', app], { stdio: 'inherit' });
  execFileSync('/usr/bin/codesign', ['--verify', '--deep', '--strict', app], { stdio: 'inherit' });
};
