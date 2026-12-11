const { app, BrowserWindow, ipcMain, dialog, shell } = require('electron');
const path = require('path');
const fs = require('fs');
const net = require('net');
const { spawn, execFile, execSync } = require('child_process');

app.name = 'zs_sims4_viewer';

let pythonServer;
let serverPort = 3000; // default preferred port

// Check if preferred port is free, or find the next available port
function findFreePort(preferredPort = 3000) {
  return new Promise((resolve) => {
    const tryPort = (port) => {
      if (port > preferredPort + 100) {
        return resolve(preferredPort);
      }
      const srv = net.createServer();
      srv.once('error', (err) => {
        // Handle EADDRINUSE, EACCES (Windows WSAEACCES 10013 when port is locked/reserved by another app or proxy), etc.
        tryPort(port + 1);
      });
      srv.once('listening', () => {
        srv.close(() => resolve(port));
      });
      srv.listen(port, '127.0.0.1');
    };
    tryPort(preferredPort);
  });
}

let lastShellOpen = { url: '', time: 0 };
async function safeOpenExternal(url) {
  if (!url || typeof url !== 'string' || (!url.startsWith('https://') && !url.startsWith('http://'))) {
    return false;
  }
  const now = Date.now();
  if (lastShellOpen.url === url && (now - lastShellOpen.time) < 1000) {
    return true;
  }
  lastShellOpen = { url, time: now };
  try {
    await shell.openExternal(url);
    return true;
  } catch (e) {
    console.error('Error opening external URL:', e);
    return false;
  }
}

function createWindow() {
  const mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    backgroundColor: '#090B10',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      nodeIntegration: false,
      contextIsolation: true
    },
    icon: path.join(__dirname, 'public', 'favicon.ico'),
    titleBarStyle: 'hidden',
    titleBarOverlay: {
      color: '#090B10',
      symbolColor: '#8E9BAE',
      height: 32
    }
  });

  mainWindow.setMenuBarVisibility(false);

  const showFallback = setTimeout(() => {
    if (!mainWindow.isDestroyed() && !mainWindow.isVisible()) {
      mainWindow.maximize();
      mainWindow.show();
    }
  }, 3000);

  mainWindow.once('ready-to-show', () => {
    clearTimeout(showFallback);
    if (!mainWindow.isDestroyed()) {
      mainWindow.maximize();
      mainWindow.show();
    }
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url && (url.startsWith('https://') || url.startsWith('http://'))) {
      safeOpenExternal(url);
      return { action: 'deny' };
    }
    return { action: 'allow' };
  });

  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (!url || (!url.startsWith('https://') && !url.startsWith('http://'))) {
      return;
    }
    try {
      const targetOrigin = new URL(url).origin;
      const appOrigin = `http://127.0.0.1:${serverPort}`;
      if (targetOrigin !== appOrigin) {
        event.preventDefault();
        safeOpenExternal(url);
      }
    } catch (e) {
      event.preventDefault();
      safeOpenExternal(url);
    }
  });
  mainWindow.webContents.on('console-message', (event, level, message, line, sourceId) => {
    const msg = (typeof event === 'object' && event !== null && event.message !== undefined) ? event.message : message;
    const lvl = (typeof event === 'object' && event !== null && event.level !== undefined) ? event.level : level;
    const src = (typeof event === 'object' && event !== null && event.sourceId !== undefined) ? event.sourceId : sourceId;
    const ln = (typeof event === 'object' && event !== null && event.line !== undefined) ? event.line : line;
    console.log(`BROWSER [${lvl}]: ${msg} (${src}:${ln})`);
  });

  const http = require('http');
  // Only load the URL when the server responds with HTTP 200.
  // Retries prevent loading a stale 404 from a lingering old process.
  function loadServerURL(win, retries = 300) {
    const req = http.get(`http://127.0.0.1:${serverPort}`, (res) => {
      res.resume(); // drain response body to free socket
      if (res.statusCode === 200) {
        if (!win.isDestroyed()) {
          win.loadURL(`http://127.0.0.1:${serverPort}`).catch(() => {});
        }
      } else {
        // Got a response but not 200 — keep waiting
        const delay = retries > 270 ? 100 : 300;
        if (retries > 0 && !win.isDestroyed()) {
          setTimeout(() => loadServerURL(win, retries - 1), delay);
        } else if (!win.isDestroyed()) {
          setTimeout(() => loadServerURL(win, 50), 1000);
        }
      }
    });
    req.on('error', () => {
      const delay = retries > 270 ? 100 : 300;
      if (retries > 0 && !win.isDestroyed()) {
        setTimeout(() => loadServerURL(win, retries - 1), delay);
      } else if (!win.isDestroyed()) {
        setTimeout(() => loadServerURL(win, 50), 1000);
      }
    });
    req.setTimeout(1000, () => { req.destroy(); });
  }

  // Auto retry if navigation fails due to connection refused while backend is booting
  mainWindow.webContents.on('did-fail-load', (event, errorCode, errorDescription, validatedURL) => {
    if (errorCode === -102 /* ERR_CONNECTION_REFUSED */ || errorCode === -105 /* ERR_NAME_NOT_RESOLVED */) {
      setTimeout(() => {
        if (!mainWindow.isDestroyed()) {
          loadServerURL(mainWindow, 50);
        }
      }, 1000);
    }
  });

  loadServerURL(mainWindow);
}

function isPortFree(port) {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.once('error', () => resolve(false));
    srv.once('listening', () => srv.close(() => resolve(true)));
    srv.listen(port, '127.0.0.1');
  });
}

app.whenReady().then(async () => {
  // Only kill lingering server processes if preferred port 3000 is actually occupied,
  // avoiding up to 6s of synchronous taskkill overhead on clean startups.
  if (!(await isPortFree(3000))) {
    try {
      execSync('taskkill /F /IM SIMS4VIEWERZS.exe /T', { windowsHide: true, timeout: 2000, stdio: 'ignore' });
    } catch(e) { /* none running, that's fine */ }
    try {
      execSync('taskkill /F /IM server.exe /T', { windowsHide: true, timeout: 2000, stdio: 'ignore' });
    } catch(e) { /* none running, that's fine */ }
  }

  // Use port 3000 consistently so localStorage origin remains stable across app restarts
  serverPort = await findFreePort(3000);

  // In production use bundled SIMS4VIEWERZS.exe (with fallback to server.exe), in dev fall back to python.
  // Resolve from app.asar.unpacked first because Electron's patched fs.existsSync returns true for files inside app.asar,
  // whereas Windows CreateProcess (spawn) cannot execute an .exe or set cwd inside an .asar archive.
  const unpackedDir = __dirname.includes('app.asar') && !__dirname.includes('app.asar.unpacked')
    ? __dirname.replace('app.asar', 'app.asar.unpacked')
    : __dirname;
  let serverExe = path.join(unpackedDir, 'SIMS4VIEWERZS', 'SIMS4VIEWERZS.exe');
  if (!fs.existsSync(serverExe)) {
    serverExe = path.join(unpackedDir, 'SIMS4VIEWERZS.exe');
  }
  if (!fs.existsSync(serverExe)) {
    serverExe = path.join(unpackedDir, 'server.exe');
  }
  const isProduction = app.isPackaged && fs.existsSync(serverExe);

  const userDataPath = app.getPath('userData');
  const serverEnv = { 
    ...process.env, 
    FLASK_PORT: String(serverPort),
    ZS_BASE_DIR: unpackedDir,
    ZS_USER_DATA: userDataPath,
    PYTHONUNBUFFERED: '1'
  };

  if (isProduction) {
    const serverCwd = path.dirname(serverExe);
    pythonServer = spawn(serverExe, [], { cwd: serverCwd, windowsHide: true, env: serverEnv });
  } else {
    pythonServer = spawn('python', ['-u', 'server.py'], { cwd: __dirname, env: serverEnv });
  }
  
  pythonServer.stdout.on('data', (data) => console.log(`Flask: ${data}`));
  pythonServer.stderr.on('data', (data) => console.error(`Flask Error: ${data}`));
  pythonServer.on('error', (err) => console.error(`Flask Spawn Error:`, err));
  pythonServer.on('exit', (code, signal) => console.log(`Flask process exited with code ${code}, signal ${signal}`));

  createWindow();

  app.on('activate', function () {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});


app.on('before-quit', () => {
    if (pythonServer && pythonServer.pid) {
        // Kill entire process tree (server.exe + its worker children)
        try {
            execSync(`taskkill /F /T /PID ${pythonServer.pid}`, { windowsHide: true, timeout: 3000, stdio: 'ignore' });
        } catch(e) {
            try { pythonServer.kill(); } catch(e2) {}
        }
    }
});

app.on('window-all-closed', function () {
  if (process.platform !== 'darwin') app.quit();
});

// --- IPC Handlers ---
const fontList = require('font-list');

ipcMain.handle('api:getSystemFonts', async () => {
    try {
        const fonts = await fontList.getFonts();
        return fonts.map(f => f.replace(/^"|"$/g, ''));
    } catch (e) {
        console.error('Error getting fonts:', e);
        return [];
    }
});

ipcMain.handle('dialog:openDirectory', async (event, options) => {
  const win = BrowserWindow.fromWebContents(event.sender);
  const opts = Object.assign({
    properties: ['openDirectory'],
    title: 'Выберите папку'
  }, options || {});
  const { canceled, filePaths } = await dialog.showOpenDialog(win, opts);
  if (canceled || !filePaths || filePaths.length === 0) {
    return null;
  } else {
    return filePaths[0];
  }
});

ipcMain.handle('dialog:openFile', async (event, filters) => {
  const { canceled, filePaths } = await dialog.showOpenDialog({
    properties: ['openFile'],
    title: 'Выберите файл',
    filters: filters || [
      { name: 'Исполняемые файлы (*.exe)', extensions: ['exe'] },
      { name: 'Все файлы', extensions: ['*'] }
    ]
  });
  if (canceled || !filePaths || filePaths.length === 0) {
    return null;
  } else {
    return filePaths[0];
  }
});

ipcMain.handle('dialog:openFiles', async (event, options) => {
  const win = BrowserWindow.fromWebContents(event.sender);
  const opts = {
    properties: ['openFile', 'multiSelections'],
    title: 'Выберите файлы',
    filters: [
      { name: 'Sims 4 Package (*.package)', extensions: ['package'] },
      { name: 'Все файлы (*.*)', extensions: ['*'] }
    ]
  };
  if (Array.isArray(options)) {
    opts.filters = options;
  } else if (options && typeof options === 'object') {
    Object.assign(opts, options);
    if (!opts.properties) {
      opts.properties = ['openFile', 'multiSelections'];
    }
  }
  const { canceled, filePaths } = await dialog.showOpenDialog(win, opts);
  if (canceled || !filePaths || filePaths.length === 0) {
    return [];
  }
  return filePaths;
});

ipcMain.handle('dialog:saveFile', async (event, options) => {
  try {
    const win = BrowserWindow.fromWebContents(event.sender);
    const opts = Object.assign({}, options || {});
    if (!opts.title) {
      opts.title = 'Сохранить файл';
    }
    if (!opts.filters || opts.filters.length === 0) {
      opts.filters = [{ name: 'ZIP Archive (*.zip)', extensions: ['zip'] }];
    }
    const desktopDir = app.getPath('desktop') || app.getPath('downloads') || '';
    if (opts.defaultPath && !path.isAbsolute(opts.defaultPath) && desktopDir) {
      opts.defaultPath = path.join(desktopDir, opts.defaultPath);
    } else if (!opts.defaultPath && desktopDir) {
      opts.defaultPath = path.join(desktopDir, 'Household.zip');
    }

    let res;
    try {
      res = (win && !win.isDestroyed())
        ? await dialog.showSaveDialog(win, opts)
        : await dialog.showSaveDialog(opts);
    } catch (winErr) {
      console.warn('dialog.showSaveDialog with win failed, falling back to standalone:', winErr);
      res = await dialog.showSaveDialog(opts);
    }

    if (!res || res.canceled || !res.filePath) {
      return null;
    }
    return res.filePath;
  } catch (err) {
    console.error('dialog:saveFile unhandled error:', err);
    return null;
  }
});

ipcMain.handle('window:setTitleBarOverlay', async (event, overlay) => {
  try {
    const win = BrowserWindow.fromWebContents(event.sender);
    if (win && typeof win.setTitleBarOverlay === 'function' && overlay) {
      win.setTitleBarOverlay(overlay);
      return true;
    }
  } catch (err) {
    console.error('Failed to set titleBarOverlay:', err);
  }
  return false;
});

ipcMain.handle('api:showItemInFolder', async (event, fullPath) => {
  if (fullPath) {
    try {
      if (fs.existsSync(fullPath) && fs.statSync(fullPath).isDirectory()) {
        shell.openPath(fullPath);
      } else {
        shell.showItemInFolder(fullPath);
      }
      return true;
    } catch (e) {
      console.error('Error in showItemInFolder:', e);
    }
  }
  return false;
});

ipcMain.handle('api:openExternal', async (event, url) => {
  return await safeOpenExternal(url);
});

ipcMain.handle('api:openInS4S', async (event, relPath) => {
  let config = {};
  try {
    const candidates = [
      path.join(app.getPath('userData'), 'config.json'),
      path.join(__dirname, 'config.json')
    ];
    for (const cp of candidates) {
      if (fs.existsSync(cp)) {
        config = JSON.parse(fs.readFileSync(cp, 'utf8')) || {};
        break;
      }
    }
  } catch (e) {}

  let fullFilePath = relPath;
  if (!path.isAbsolute(fullFilePath)) {
    const modsDir = config.modsDir || '';
    if (modsDir) fullFilePath = path.join(modsDir, relPath);
  }

  if (!fs.existsSync(fullFilePath)) {
    return { success: false, error: 'Файл мода не найден: ' + fullFilePath };
  }

  const s4sSetting = config.s4sPath || '';
  const candidates = [
    s4sSetting,
    'C:\\Program Files (x86)\\Sims 4 Studio\\S4Studio.exe',
    'C:\\Program Files\\Sims 4 Studio\\S4Studio.exe',
    'C:\\Program Files (x86)\\Sims 4 Studio (Wishes)\\S4Studio.exe',
    'C:\\Program Files\\Sims 4 Studio (Wishes)\\S4Studio.exe',
    path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Sims 4 Studio', 'S4Studio.exe'),
    path.join(process.env.ProgramFiles || '', 'Sims 4 Studio', 'S4Studio.exe'),
    path.join(process.env['ProgramFiles(x86)'] || '', 'Sims 4 Studio', 'S4Studio.exe')
  ].filter(Boolean);

  let foundExe = null;
  for (let cand of candidates) {
    try {
      if (fs.existsSync(cand)) {
        const stat = fs.statSync(cand);
        if (stat.isDirectory()) {
          for (let name of ['S4Studio.exe', 'Sims4Studio.exe']) {
            const inDir = path.join(cand, name);
            if (fs.existsSync(inDir)) {
              foundExe = inDir;
              break;
            }
          }
          if (foundExe) break;
        } else if (stat.isFile()) {
          foundExe = cand;
          break;
        }
      }
    } catch (e) {}
  }

  if (!foundExe) {
    return { success: false, not_found: true, error: 'Sims 4 Studio не найден. Укажите путь к S4Studio.exe в настройках приложения.' };
  }

  try {
    spawn(foundExe, [fullFilePath], { detached: true, stdio: 'ignore' }).unref();
    return { success: true, exe: foundExe, file: fullFilePath };
  } catch (err) {
    return { success: false, error: err.message };
  }
});

// --- Auto-Updater IPC Handlers ---
function getAppEditionInfo() {
  let isPortable = Boolean(process.env.PORTABLE_EXECUTABLE_DIR || process.env.PORTABLE_EXECUTABLE_FILE || process.env.PORTABLE_EXECUTABLE_APP_FILENAME);
  let edition = 'public';
  let buildType = isPortable ? 'portable' : 'nsis';
  try {
    const editionPath = path.join(__dirname, 'public', 'edition.json');
    if (fs.existsSync(editionPath)) {
      const data = JSON.parse(fs.readFileSync(editionPath, 'utf8'));
      if (data) {
        if (data.edition) edition = data.edition;
        if (data.buildType === 'portable') {
          isPortable = true;
          buildType = 'portable';
        }
      }
    }
  } catch (e) {}

  let version = '1.261';
  try {
    const verPath = path.join(__dirname, 'public', 'version.txt');
    if (fs.existsSync(verPath)) {
      version = (fs.readFileSync(verPath, 'utf8') || '').trim();
    }
  } catch (e) {}

  return { isPortable, edition, buildType, version };
}

ipcMain.handle('updater:getAppBuildInfo', async () => {
  return getAppEditionInfo();
});

ipcMain.handle('updater:checkUpdate', async () => {
  try {
    const res = await fetch('https://api.github.com/repos/zsofts/Sims4Viewer/releases/latest', {
      headers: {
        'User-Agent': 'Sims4Viewer-App',
        'Accept': 'application/vnd.github.v3+json'
      }
    });

    if (!res.ok) {
      return { success: false, error: `GitHub API error: ${res.status} ${res.statusText}` };
    }

    const data = await res.json();
    const assets = (data.assets || []).map(a => ({
      id: a.id,
      name: a.name,
      size: a.size,
      downloadUrl: a.browser_download_url
    }));

    return {
      success: true,
      tagName: data.tag_name || '',
      name: data.name || data.tag_name || '',
      body: data.body || '',
      htmlUrl: data.html_url || 'https://github.com/zsofts/Sims4Viewer/releases',
      publishedAt: data.published_at || '',
      assets
    };
  } catch (err) {
    console.error('[Updater] Failed to check for updates:', err);
    return { success: false, error: err.message };
  }
});

ipcMain.handle('updater:downloadAndInstall', async (event, downloadUrl) => {
  if (!downloadUrl) {
    return { success: false, error: 'Download URL is missing' };
  }

  let tempFilePath = null;
  try {
    const parsedUrl = new URL(downloadUrl);
    const fileName = path.basename(parsedUrl.pathname) || 'Sims4ViewerSetup.exe';
    tempFilePath = path.join(app.getPath('temp'), fileName);

    // Delete any previous temp file with same name
    if (fs.existsSync(tempFilePath)) {
      try { fs.unlinkSync(tempFilePath); } catch (e) {}
    }

    const response = await fetch(downloadUrl, {
      headers: { 'User-Agent': 'Sims4Viewer-App' },
      redirect: 'follow'
    });

    if (!response.ok) {
      throw new Error(`Download failed with status ${response.status}: ${response.statusText}`);
    }

    const totalBytes = parseInt(response.headers.get('content-length') || '0', 10);
    let receivedBytes = 0;
    const fileStream = fs.createWriteStream(tempFilePath);

    const reader = response.body.getReader();

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      fileStream.write(Buffer.from(value));
      receivedBytes += value.length;

      const percent = totalBytes > 0 ? Math.min(100, Math.round((receivedBytes / totalBytes) * 100)) : 0;
      if (!event.sender.isDestroyed()) {
        event.sender.send('updater:downloadProgress', {
          percent,
          receivedBytes,
          totalBytes
        });
      }
    }

    await new Promise((resolve, reject) => {
      fileStream.end(() => resolve());
      fileStream.on('error', reject);
    });

    // Notify renderer that download finished
    if (!event.sender.isDestroyed()) {
      event.sender.send('updater:downloadProgress', {
        percent: 100,
        receivedBytes,
        totalBytes,
        isComplete: true
      });
    }

    // Spawn detached installer process
    const installer = spawn(tempFilePath, [], {
      detached: true,
      stdio: 'ignore'
    });
    installer.unref();

    // Kill Python backend processes cleanly before exiting Electron
    if (pythonServer && pythonServer.pid) {
      try {
        execSync(`taskkill /F /T /PID ${pythonServer.pid}`, { windowsHide: true, timeout: 3000, stdio: 'ignore' });
      } catch (e) {
        try { pythonServer.kill(); } catch (e2) {}
      }
    }
    try {
      execSync('taskkill /F /IM SIMS4VIEWERZS.exe /T', { windowsHide: true, timeout: 3000, stdio: 'ignore' });
    } catch(e) {}
    try {
      execSync('taskkill /F /IM server.exe /T', { windowsHide: true, timeout: 3000, stdio: 'ignore' });
    } catch(e) {}

    // Give installer a moment to initialize and quit Electron
    setTimeout(() => {
      app.quit();
    }, 500);

    return { success: true };
  } catch (err) {
    console.error('[Updater] Download & Install failed:', err);
    if (tempFilePath && fs.existsSync(tempFilePath)) {
      try { fs.unlinkSync(tempFilePath); } catch (e) {}
    }
    return { success: false, error: err.message };
  }
});


