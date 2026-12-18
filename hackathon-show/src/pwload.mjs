// Loads Playwright for the check scripts: from the project (npm i -D playwright) or the global install (npm i -g playwright).
// Browsers: npx playwright install chromium
import { createRequire } from 'module'; import path from 'path'; import { execSync } from 'child_process';
const require = createRequire(import.meta.url);
let pw;
try { pw = require('playwright'); }
catch (e) {
  const root = execSync('npm root -g', { encoding: 'utf8' }).trim();
  try { pw = require(path.join(root, 'playwright')); }
  catch (e2) { console.error('Playwright not found. Install it: npm i -g playwright && npx playwright install chromium'); process.exit(2); }
}
export default pw;
