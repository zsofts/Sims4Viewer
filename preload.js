const { contextBridge, ipcRenderer, webFrame, webUtils } = require('electron');

// Restore saved UI scale & font size as early as possible
try {
  const savedScale = parseFloat(localStorage.getItem('zs_sims4_ui_scale'));
  if (savedScale && savedScale >= 50 && savedScale <= 250) {
    webFrame.setZoomFactor(savedScale / 100);
  }
} catch (e) { }

try {
  const savedFontSize = parseInt(localStorage.getItem('zs_sims4_ui_font_size'), 10);
  if (savedFontSize && savedFontSize >= 10 && savedFontSize <= 24) {
    document.documentElement.style.setProperty('--app-font-scale', (savedFontSize / 13).toFixed(4));
    document.documentElement.style.setProperty('--app-base-font-size', `${savedFontSize}px`);
  }
} catch (e) { }

contextBridge.exposeInMainWorld('electronAPI', {
  setZoomFactor: (factor) => {
    try {
      if (webFrame && typeof webFrame.setZoomFactor === 'function') {
        webFrame.setZoomFactor(factor);
        return true;
      }
    } catch (e) {
      console.error('setZoomFactor error:', e);
    }
    return false;
  },
  getZoomFactor: () => {
    try {
      if (webFrame && typeof webFrame.getZoomFactor === 'function') {
        return webFrame.getZoomFactor();
      }
    } catch (e) { }
    return 1.0;
  },
  selectFolder: (options) => ipcRenderer.invoke('dialog:openDirectory', options),
  selectFile: (filters) => ipcRenderer.invoke('dialog:openFile', filters),
  selectFiles: (options) => ipcRenderer.invoke('dialog:openFiles', options),
  getPathForFile: (file) => {
    try {
      if (webUtils && typeof webUtils.getPathForFile === 'function') {
        return webUtils.getPathForFile(file);
      }
    } catch (e) {
      console.error('getPathForFile error:', e);
    }
    return (file && file.path) || '';
  },
  getSystemFonts: () => ipcRenderer.invoke('api:getSystemFonts'),
  openInS4S: (filePath) => ipcRenderer.invoke('api:openInS4S', filePath),
  showItemInFolder: (fullPath) => ipcRenderer.invoke('api:showItemInFolder', fullPath),
  saveFile: (options) => ipcRenderer.invoke('dialog:saveFile', options),
  setTitleBarOverlay: (overlay) => ipcRenderer.invoke('window:setTitleBarOverlay', overlay),
  openExternal: (url) => ipcRenderer.invoke('api:openExternal', url),
  getAppBuildInfo: () => ipcRenderer.invoke('updater:getAppBuildInfo'),
  checkUpdate: () => ipcRenderer.invoke('updater:checkUpdate'),
  downloadAndInstall: (downloadUrl) => ipcRenderer.invoke('updater:downloadAndInstall', downloadUrl),
  onDownloadProgress: (callback) => {
    const handler = (event, data) => callback(data);
    ipcRenderer.on('updater:downloadProgress', handler);
    return () => ipcRenderer.removeListener('updater:downloadProgress', handler);
  }
});

window.addEventListener('error', (e) => {
  console.error('[UNHANDLED_ERROR]', e.message, e.filename, e.lineno, e.colno, e.error ? e.error.stack : '');
});
window.addEventListener('unhandledrejection', (e) => {
  console.error('[UNHANDLED_REJECTION]', e.reason ? (e.reason.stack || e.reason) : e);
});
