/**
 * ZS SIMS 4 VIEWER - Build Server Script
 * Prioritizes Anaconda/Miniconda Python (with Intel MKL, OpenMP & wide CPU compatibility)
 * and falls back to python in PATH.
 */

const { spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const rootDir = path.resolve(__dirname, '..');
const pkgPath = path.join(rootDir, 'package.json');
const versionInfoPath = path.join(rootDir, 'file_version_info.txt');

// 0. Preflight integrity check for critical frontend assets (prevents empty or truncated builds)
const criticalAssets = [
  { rel: 'public/index.html', minSize: 1024, mustEndWith: '</html>' },
  { rel: 'public/style.css', minSize: 1024 },
  { rel: 'public/i18n.js', minSize: 1024 },
  { rel: 'public/app.js', minSize: 1024 },
  { rel: 'public/lazy_loader.js', minSize: 1024 },
  { rel: 'public/game_catalog.js', minSize: 1024 }
];
for (const asset of criticalAssets) {
  const fullPath = path.join(rootDir, asset.rel);
  if (!fs.existsSync(fullPath)) {
    console.error(`[build-server] ERROR: Missing critical asset: ${asset.rel}`);
    process.exit(1);
  }
  const stat = fs.statSync(fullPath);
  if (!stat.isFile() || stat.size < asset.minSize) {
    console.error(`[build-server] ERROR: Critical asset is empty or too small (${stat.size} bytes): ${asset.rel}`);
    process.exit(1);
  }
  const content = fs.readFileSync(fullPath, 'utf8');
  if (content.includes('truncated for diff preview')) {
    console.error(`[build-server] ERROR: Corrupted diff-preview truncation marker detected in ${asset.rel}`);
    process.exit(1);
  }
  if (asset.mustEndWith && !content.toLowerCase().includes(asset.mustEndWith)) {
    console.error(`[build-server] ERROR: ${asset.rel} is missing expected closing tag ${asset.mustEndWith}`);
    process.exit(1);
  }
}
console.log('[build-server] Frontend asset integrity check passed.');

// 1. Terminate any running instances of the server to avoid locked file errors
console.log('[build-server] Checking and terminating running backend processes...');
try {
  spawnSync('taskkill', ['/F', '/IM', 'SIMS4VIEWERZS.exe', '/T'], { stdio: 'ignore' });
  spawnSync('taskkill', ['/F', '/IM', 'server.exe', '/T'], { stdio: 'ignore' });
} catch (e) {
  // ignore
}

// 2. Sync file_version_info.txt with package.json
try {
  if (fs.existsSync(pkgPath) && fs.existsSync(versionInfoPath)) {
    const pkg = JSON.parse(fs.readFileSync(pkgPath, 'utf8'));
    const semver = (pkg.version || '1.140.0').split('.');
    const major = parseInt(semver[0] || '1', 10);
    const minor = parseInt(semver[1] || '140', 10);
    const patch = parseInt(semver[2] || '0', 10);
    const verTuple = `(${major}, ${minor}, ${patch}, 0)`;
    const verStr = `'${major}.${minor}.${patch}.0'`;

    let infoContent = fs.readFileSync(versionInfoPath, 'utf8');
    infoContent = infoContent
      .replace(/filevers=\(\d+,\s*\d+,\s*\d+,\s*\d+\)/, `filevers=${verTuple}`)
      .replace(/prodvers=\(\d+,\s*\d+,\s*\d+,\s*\d+\)/, `prodvers=${verTuple}`)
      .replace(/StringStruct\('FileVersion',\s*'[^']+'\)/, `StringStruct('FileVersion', ${verStr})`)
      .replace(/StringStruct\('ProductVersion',\s*'[^']+'\)/, `StringStruct('ProductVersion', ${verStr})`);

    fs.writeFileSync(versionInfoPath, infoContent, 'utf8');
    console.log(`[build-server] Synced file_version_info.txt -> ${major}.${minor}.${patch}.0`);
  }
} catch (err) {
  console.warn('[build-server] Notice: could not sync file_version_info.txt:', err.message);
}

// 3. Detect and prioritize stable Python environment
const userProfile = process.env.USERPROFILE || '';
const localAppData = process.env.LOCALAPPDATA || '';

const pythonCandidates = [
  path.join(userProfile, 'anaconda3', 'python.exe'),
  path.join(userProfile, 'miniconda3', 'python.exe'),
  'C:\\ProgramData\\anaconda3\\python.exe',
  'C:\\ProgramData\\miniconda3\\python.exe',
  path.join(localAppData, 'Programs', 'Python', 'Python311', 'python.exe'),
  path.join(localAppData, 'Programs', 'Python', 'Python310', 'python.exe'),
  'python'
];

let pythonExe = 'python';
for (const cand of pythonCandidates) {
  if (cand === 'python') {
    pythonExe = 'python';
    break;
  }
  if (fs.existsSync(cand)) {
    pythonExe = cand;
    break;
  }
}

console.log(`[build-server] Selected Python interpreter: ${pythonExe}`);

// Check Python version
try {
  const verCheck = spawnSync(pythonExe, ['-c', 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")'], {
    encoding: 'utf8'
  });
  if (verCheck.stdout) {
    const pyVer = verCheck.stdout.trim();
    console.log(`[build-server] Python version: ${pyVer}`);
    if (pyVer.startsWith('3.14')) {
      console.warn('\x1b[33m%s\x1b[0m', '[WARNING] Python 3.14 detected. Consider using Anaconda Python 3.10 for maximum CPU compatibility.');
    }
  }
} catch (e) {
  // ignore
}

// 4. Clean legacy onefile executable if present, then run PyInstaller (onedir)
const legacyExePath = path.join(rootDir, 'SIMS4VIEWERZS.exe');
try {
  if (fs.existsSync(legacyExePath) && fs.statSync(legacyExePath).isFile()) {
    fs.unlinkSync(legacyExePath);
    console.log('[build-server] Removed legacy onefile SIMS4VIEWERZS.exe');
  }
} catch (err) {
  console.warn('[build-server] Notice: could not remove legacy SIMS4VIEWERZS.exe:', err.message);
}

const pyinstallerArgs = ['-m', 'PyInstaller', 'server.spec', '--distpath', '.', '--workpath', './build_tmp', '--noconfirm'];
console.log(`[build-server] Executing: ${pythonExe} ${pyinstallerArgs.join(' ')}`);

const pyDir = path.dirname(pythonExe);
const condaBin = path.join(pyDir, 'Library', 'bin');
const spawnEnv = { ...process.env };
if (fs.existsSync(condaBin)) {
  spawnEnv.PATH = `${condaBin};${path.join(pyDir, 'Scripts')};${pyDir};${spawnEnv.PATH || ''}`;
}

const result = spawnSync(pythonExe, pyinstallerArgs, {
  cwd: rootDir,
  stdio: 'inherit',
  shell: false,
  env: spawnEnv
});

if (result.status !== 0) {
  console.error(`[build-server] PyInstaller failed with exit code ${result.status}`);
  process.exit(result.status || 1);
}

const exePath = path.join(rootDir, 'SIMS4VIEWERZS', 'SIMS4VIEWERZS.exe');
if (!fs.existsSync(exePath)) {
  console.error('[build-server] ERROR: SIMS4VIEWERZS/SIMS4VIEWERZS.exe was not created!');
  process.exit(1);
}

console.log('[build-server] BUILD COMPLETED SUCCESSFULLY! Created SIMS4VIEWERZS/SIMS4VIEWERZS.exe (onedir)');
