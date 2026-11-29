/**
 * ZS SIMS 4 VIEWER - Build Edition Switcher Script
 * Usage: node scripts/set-edition.js [public|beta] [portable|nsis]
 */

const fs = require('fs');
const path = require('path');

const rootDir = path.resolve(__dirname, '..');
const publicDir = path.join(rootDir, 'public');
const pkgPath = path.join(rootDir, 'package.json');
const editionPath = path.join(publicDir, 'edition.json');
const versionPath = path.join(publicDir, 'version.txt');

const args = process.argv.slice(2);
const targetEdition = (args[0] || 'beta').toLowerCase() === 'public' ? 'public' : 'beta';
const targetBuildType = (args[1] || '').toLowerCase(); // 'portable', 'nsis', or empty

// 1. Read package.json
const pkgRaw = fs.readFileSync(pkgPath, 'utf8');
const pkg = JSON.parse(pkgRaw);

const semver = pkg.version || '0.764.0';
const shortVer = semver.replace(/\.0$/, ''); // e.g. "0.764"

// 2. Write public/edition.json
const editionData = {
  edition: targetEdition,
  name: targetEdition === 'public' ? 'Public (Standard Edition)' : 'Beta (Supporter Edition)',
  buildType: targetBuildType || 'nsis'
};
fs.writeFileSync(editionPath, JSON.stringify(editionData, null, 2) + '\n', 'utf8');
console.log(`[set-edition] Written ${editionPath} -> ${targetEdition}`);

// 3. Write public/version.txt
const versionText = `${shortVer} ${targetEdition}\n`;
fs.writeFileSync(versionPath, versionText, 'utf8');
console.log(`[set-edition] Written ${versionPath} -> ${versionText.trim()}`);

// 4. Update package.json artifact naming if required
if (pkg.build) {
  if (!pkg.build.win) pkg.build.win = {};
  if (!pkg.build.portable) pkg.build.portable = {};
  if (!pkg.build.nsis) pkg.build.nsis = {};

  if (targetEdition === 'public') {
    pkg.build.win.artifactName = '${productName}-${version}-public-portable.${ext}';
    pkg.build.portable.artifactName = '${productName}-${version}-public-portable.${ext}';
    pkg.build.nsis.artifactName = '${productName} Setup ${version}-public.${ext}';
  } else {
    pkg.build.win.artifactName = '${productName}-${version}-beta-portable.${ext}';
    pkg.build.portable.artifactName = '${productName}-${version}-beta-portable.${ext}';
    pkg.build.nsis.artifactName = '${productName} Setup ${version}-beta.${ext}';
  }
}

fs.writeFileSync(pkgPath, JSON.stringify(pkg, null, 2) + '\n', 'utf8');
console.log(`[set-edition] Updated package.json for '${targetEdition}' edition successfully.`);
