/**
 * ZS SIMS 4 VIEWER - THEME MANAGEMENT SYSTEM
 * Provides 10 built-in themes, custom theme persistence, live preview, and JSON import/export.
 */

const BUILTIN_THEMES = [
  {
    id: 'default',
    name: 'Неоновое стекло',
    subtitle: 'По умолчанию',
    isDark: true,
    palette: ['#090B10', '#101422', '#00FF99', '#00E5FF'],
    colors: {
      '--bg-primary': '#090B10',
      '--bg-secondary': '#101422',
      '--bg-card': 'rgba(18, 24, 38, 0.75)',
      '--bg-card-hover': 'rgba(26, 36, 58, 0.9)',
      '--bg-glass': 'rgba(16, 22, 36, 0.65)',
      '--accent-plumbob': '#00FF99',
      '--accent-cyan': '#00E5FF',
      '--accent-violet': '#7C4DFF',
      '--accent-pink': '#FF4081',
      '--accent-orange': '#FF9100',
      '--text-main': '#F0F4FC',
      '--text-muted': '#8E9BAE',
      '--text-dim': '#5C677D',
      '--border-glass': 'rgba(255, 255, 255, 0.08)',
      '--border-active': 'rgba(0, 255, 153, 0.4)',
      '--glow-plumbob': '0 0 20px rgba(0, 255, 153, 0.25)',
      '--glow-cyan': '0 0 20px rgba(0, 229, 255, 0.25)',
      '--glass-blur': '16px',
      '--radius-md': '12px',
      '--radius-lg': '16px'
    }
  },
  {
    id: 'light-crystal',
    name: 'Кристалл',
    subtitle: 'Светлая тема',
    isDark: false,
    palette: ['#F1F5F9', '#FFFFFF', '#0EA5E9', '#10B981'],
    colors: {
      '--bg-primary': '#F1F5F9',
      '--bg-secondary': '#FFFFFF',
      '--bg-card': 'rgba(255, 255, 255, 0.75)',
      '--bg-card-hover': 'rgba(255, 255, 255, 0.9)',
      '--bg-glass': 'rgba(255, 255, 255, 0.7)',
      '--accent-plumbob': '#10B981',
      '--accent-cyan': '#0284C7',
      '--accent-violet': '#6366F1',
      '--accent-pink': '#EC4899',
      '--accent-orange': '#F59E0B',
      '--text-main': '#0F172A',
      '--text-muted': '#475569',
      '--text-dim': '#64748B',
      '--border-glass': 'rgba(15, 23, 42, 0.12)',
      '--border-active': 'rgba(2, 132, 199, 0.5)',
      '--glow-plumbob': '0 0 16px rgba(16, 185, 129, 0.2)',
      '--glow-cyan': '0 0 16px rgba(2, 132, 199, 0.2)',
      '--glass-blur': '12px',
      '--viewport-bg': 'radial-gradient(circle at center, #FFFFFF 0%, #E2E8F0 100%)',
      '--radius-md': '12px',
      '--radius-lg': '16px'
    }
  },
  {
    id: 'deep-black',
    name: 'Глубокий чёрный',
    subtitle: 'OLED Black',
    isDark: true,
    palette: ['#000000', '#0A0A0C', '#38BDF8', '#4ADE80'],
    colors: {
      '--bg-primary': '#000000',
      '--bg-secondary': '#0A0A0D',
      '--bg-card': 'rgba(16, 16, 20, 0.9)',
      '--bg-card-hover': 'rgba(28, 28, 35, 0.95)',
      '--bg-glass': 'rgba(10, 10, 14, 0.85)',
      '--accent-plumbob': '#4ADE80',
      '--accent-cyan': '#38BDF8',
      '--accent-violet': '#818CF8',
      '--accent-pink': '#F472B6',
      '--accent-orange': '#FB923C',
      '--text-main': '#F8FAFC',
      '--text-muted': '#94A3B8',
      '--text-dim': '#64748B',
      '--border-glass': 'rgba(255, 255, 255, 0.09)',
      '--border-active': 'rgba(56, 189, 248, 0.45)',
      '--glow-plumbob': '0 0 18px rgba(74, 222, 128, 0.25)',
      '--glow-cyan': '0 0 18px rgba(56, 189, 248, 0.25)',
      '--glass-blur': '16px',
      '--radius-md': '12px',
      '--radius-lg': '16px'
    }
  },
  {
    id: 'frosted-glass',
    name: 'Стекло',
    subtitle: 'Glassmorphism',
    isDark: true,
    palette: ['#060B18', '#0B132B', '#00F5D4', '#7B2CBF'],
    colors: {
      '--bg-primary': '#060B18',
      '--bg-secondary': 'rgba(11, 19, 43, 0.55)',
      '--bg-card': 'rgba(15, 25, 55, 0.45)',
      '--bg-card-hover': 'rgba(25, 40, 85, 0.65)',
      '--bg-glass': 'rgba(11, 19, 43, 0.45)',
      '--accent-plumbob': '#00F5D4',
      '--accent-cyan': '#00BBF9',
      '--accent-violet': '#9D4EDD',
      '--accent-pink': '#F15BB5',
      '--accent-orange': '#FEE440',
      '--text-main': '#FFFFFF',
      '--text-muted': '#A5B4FC',
      '--text-dim': '#6366F1',
      '--border-glass': 'rgba(255, 255, 255, 0.16)',
      '--border-active': 'rgba(0, 245, 212, 0.55)',
      '--glow-plumbob': '0 0 24px rgba(0, 245, 212, 0.35)',
      '--glow-cyan': '0 0 24px rgba(0, 187, 249, 0.35)',
      '--glass-blur': '28px',
      '--radius-md': '16px',
      '--radius-lg': '20px'
    }
  },
  {
    id: 'cosmos-nebula',
    name: 'Космос',
    subtitle: 'Nebula Deep',
    isDark: true,
    palette: ['#070814', '#0F1026', '#C084FC', '#38BDF8'],
    colors: {
      '--bg-primary': '#070814',
      '--bg-secondary': '#0E1128',
      '--bg-card': 'rgba(22, 20, 52, 0.75)',
      '--bg-card-hover': 'rgba(34, 30, 80, 0.9)',
      '--bg-glass': 'rgba(15, 17, 40, 0.7)',
      '--accent-plumbob': '#A855F7',
      '--accent-cyan': '#38BDF8',
      '--accent-violet': '#6366F1',
      '--accent-pink': '#F43F5E',
      '--accent-orange': '#FB7185',
      '--text-main': '#F5F3FF',
      '--text-muted': '#A5B4FC',
      '--text-dim': '#6B7280',
      '--border-glass': 'rgba(168, 85, 247, 0.18)',
      '--border-active': 'rgba(192, 132, 252, 0.5)',
      '--glow-plumbob': '0 0 22px rgba(168, 85, 247, 0.35)',
      '--glow-cyan': '0 0 22px rgba(56, 189, 248, 0.3)',
      '--glass-blur': '18px',
      '--radius-md': '14px',
      '--radius-lg': '18px'
    }
  },
  {
    id: 'cyberpunk-2077',
    name: 'Киберпанк',
    subtitle: 'Night City',
    isDark: true,
    palette: ['#0B0D13', '#131722', '#FFE600', '#00F0FF'],
    colors: {
      '--bg-primary': '#0B0D13',
      '--bg-secondary': '#131722',
      '--bg-card': 'rgba(24, 28, 42, 0.8)',
      '--bg-card-hover': 'rgba(36, 42, 64, 0.95)',
      '--bg-glass': 'rgba(19, 23, 34, 0.75)',
      '--accent-plumbob': '#FFE600',
      '--accent-cyan': '#00F0FF',
      '--accent-violet': '#FF0055',
      '--accent-pink': '#FF007F',
      '--accent-orange': '#FF7700',
      '--text-main': '#F4F4F5',
      '--text-muted': '#A1A1AA',
      '--text-dim': '#52525B',
      '--border-glass': 'rgba(255, 230, 0, 0.18)',
      '--border-active': 'rgba(0, 240, 255, 0.6)',
      '--glow-plumbob': '0 0 22px rgba(255, 230, 0, 0.35)',
      '--glow-cyan': '0 0 22px rgba(0, 240, 255, 0.35)',
      '--glass-blur': '14px',
      '--radius-md': '10px',
      '--radius-lg': '14px'
    }
  },
  {
    id: 'matrix-emerald',
    name: 'Изумруд',
    subtitle: 'Matrix Tech',
    isDark: true,
    palette: ['#050E09', '#0A1A11', '#00FF66', '#22C55E'],
    colors: {
      '--bg-primary': '#050E09',
      '--bg-secondary': '#0A1A11',
      '--bg-card': 'rgba(14, 32, 22, 0.8)',
      '--bg-card-hover': 'rgba(22, 48, 33, 0.95)',
      '--bg-glass': 'rgba(10, 26, 17, 0.75)',
      '--accent-plumbob': '#00FF66',
      '--accent-cyan': '#34D399',
      '--accent-violet': '#10B981',
      '--accent-pink': '#059669',
      '--accent-orange': '#84CC16',
      '--text-main': '#ECFDF5',
      '--text-muted': '#6EE7B7',
      '--text-dim': '#047857',
      '--border-glass': 'rgba(0, 255, 102, 0.16)',
      '--border-active': 'rgba(0, 255, 102, 0.5)',
      '--glow-plumbob': '0 0 22px rgba(0, 255, 102, 0.35)',
      '--glow-cyan': '0 0 22px rgba(52, 211, 153, 0.3)',
      '--glass-blur': '16px',
      '--radius-md': '12px',
      '--radius-lg': '16px'
    }
  },
  {
    id: 'sunset-synthwave',
    name: 'Закат',
    subtitle: 'Synthwave',
    isDark: true,
    palette: ['#12081C', '#1D0F2E', '#FF7A00', '#FF007F'],
    colors: {
      '--bg-primary': '#12081C',
      '--bg-secondary': '#1D0F2E',
      '--bg-card': 'rgba(38, 20, 58, 0.78)',
      '--bg-card-hover': 'rgba(56, 30, 86, 0.92)',
      '--bg-glass': 'rgba(29, 15, 46, 0.72)',
      '--accent-plumbob': '#FF7A00',
      '--accent-cyan': '#FF007F',
      '--accent-violet': '#9D4EDD',
      '--accent-pink': '#FF00AA',
      '--accent-orange': '#FFAA00',
      '--text-main': '#FDF4FF',
      '--text-muted': '#E9D5FF',
      '--text-dim': '#7E22CE',
      '--border-glass': 'rgba(255, 0, 127, 0.2)',
      '--border-active': 'rgba(255, 122, 0, 0.55)',
      '--glow-plumbob': '0 0 24px rgba(255, 122, 0, 0.35)',
      '--glow-cyan': '0 0 24px rgba(255, 0, 127, 0.35)',
      '--glass-blur': '16px',
      '--radius-md': '14px',
      '--radius-lg': '18px'
    }
  },
  {
    id: 'nordic-frost',
    name: 'Ледник',
    subtitle: 'Nordic Frost',
    isDark: true,
    palette: ['#07101B', '#0E1D30', '#38BDF8', '#7DD3FC'],
    colors: {
      '--bg-primary': '#07101B',
      '--bg-secondary': '#0E1D30',
      '--bg-card': 'rgba(18, 35, 58, 0.8)',
      '--bg-card-hover': 'rgba(28, 52, 85, 0.95)',
      '--bg-glass': 'rgba(14, 29, 48, 0.75)',
      '--accent-plumbob': '#38BDF8',
      '--accent-cyan': '#7DD3FC',
      '--accent-violet': '#818CF8',
      '--accent-pink': '#BAE6FD',
      '--accent-orange': '#38BDF8',
      '--text-main': '#F0F9FF',
      '--text-muted': '#BAE6FD',
      '--text-dim': '#0369A1',
      '--border-glass': 'rgba(56, 189, 248, 0.18)',
      '--border-active': 'rgba(56, 189, 248, 0.55)',
      '--glow-plumbob': '0 0 22px rgba(56, 189, 248, 0.35)',
      '--glow-cyan': '0 0 22px rgba(125, 211, 252, 0.35)',
      '--glass-blur': '18px',
      '--radius-md': '12px',
      '--radius-lg': '16px'
    }
  },
  {
    id: 'royal-amethyst',
    name: 'Аметист',
    subtitle: 'Royal Velvet',
    isDark: true,
    palette: ['#100B1A', '#1A122B', '#A855F7', '#EAB308'],
    colors: {
      '--bg-primary': '#100B1A',
      '--bg-secondary': '#1A122B',
      '--bg-card': 'rgba(34, 24, 56, 0.8)',
      '--bg-card-hover': 'rgba(48, 34, 80, 0.95)',
      '--bg-glass': 'rgba(26, 18, 43, 0.75)',
      '--accent-plumbob': '#EAB308',
      '--accent-cyan': '#A855F7',
      '--accent-violet': '#C084FC',
      '--accent-pink': '#F43F5E',
      '--accent-orange': '#F59E0B',
      '--text-main': '#FAF5FF',
      '--text-muted': '#D8B4FE',
      '--text-dim': '#6B21A8',
      '--border-glass': 'rgba(168, 85, 247, 0.2)',
      '--border-active': 'rgba(234, 179, 8, 0.55)',
      '--glow-plumbob': '0 0 22px rgba(234, 179, 8, 0.35)',
      '--glow-cyan': '0 0 22px rgba(168, 85, 247, 0.35)',
      '--glass-blur': '16px',
      '--radius-md': '14px',
      '--radius-lg': '18px'
    }
  }
];

class ThemeManager {
  constructor() {
    this.storageKeyActive = 'zs_active_theme_id';
    this.storageKeyCustom = 'zs_custom_themes_list';
    this.activeTheme = null;
  }

  getAllThemes() {
    const custom = this.getCustomThemes();
    return [...BUILTIN_THEMES, ...custom];
  }

  getCustomThemes() {
    try {
      const data = localStorage.getItem(this.storageKeyCustom);
      return data ? JSON.parse(data) : [];
    } catch (e) {
      console.error('Failed to parse custom themes:', e);
      return [];
    }
  }

  saveCustomTheme(themeObj) {
    if (!themeObj || !themeObj.id || !themeObj.name || !themeObj.colors) {
      throw new Error('Некорректная структура темы');
    }
    const custom = this.getCustomThemes();
    const idx = custom.findIndex(t => t.id === themeObj.id);
    themeObj.isCustom = true;
    if (idx >= 0) {
      custom[idx] = themeObj;
    } else {
      custom.push(themeObj);
    }
    localStorage.setItem(this.storageKeyCustom, JSON.stringify(custom));
    return themeObj;
  }

  deleteCustomTheme(themeId) {
    let custom = this.getCustomThemes();
    custom = custom.filter(t => t.id !== themeId);
    localStorage.setItem(this.storageKeyCustom, JSON.stringify(custom));
    if (this.getActiveThemeId() === themeId) {
      this.applyTheme('default');
    }
  }

  getActiveThemeId() {
    return localStorage.getItem(this.storageKeyActive) || 'default';
  }

  getThemeById(themeId) {
    const all = this.getAllThemes();
    return all.find(t => t.id === themeId) || BUILTIN_THEMES[0];
  }

  applyTheme(themeInput, isPreview = false) {
    let theme = typeof themeInput === 'string' ? this.getThemeById(themeInput) : themeInput;
    if (!theme || !theme.colors) {
      theme = BUILTIN_THEMES[0];
    }

    const root = document.documentElement;
    for (const [prop, val] of Object.entries(theme.colors)) {
      root.style.setProperty(prop, val);
    }

    if (theme.isDark === false) {
      root.classList.add('theme-light');
      root.classList.remove('theme-dark');
      if (document.body) {
        document.body.classList.add('theme-light');
        document.body.classList.remove('theme-dark');
      }
    } else {
      root.classList.add('theme-dark');
      root.classList.remove('theme-light');
      if (document.body) {
        document.body.classList.add('theme-dark');
        document.body.classList.remove('theme-light');
      }
    }

    // Update Electron Windows Titlebar Controls Overlay (minimize, maximize, close buttons)
    if (window.electronAPI && typeof window.electronAPI.setTitleBarOverlay === 'function') {
      try {
        if (window.sims4GameTracker && window.sims4GameTracker.isGameRunning) {
          window.electronAPI.setTitleBarOverlay({
            color: '#15803d',
            symbolColor: '#ffffff',
            height: 32
          });
        } else {
          const isDark = theme.isDark !== false;
          let bgPrimary = isDark ? (theme.colors['--bg-primary'] || '#090B10') : '#ffffff';
          let symbolColor = isDark 
            ? (theme.colors['--text-muted'] || '#8E9BAE') 
            : '#0F172A';
          
          if (bgPrimary.startsWith('rgba') || bgPrimary.startsWith('rgb')) {
            bgPrimary = isDark ? '#090B10' : '#ffffff';
          }
          if (symbolColor.startsWith('rgba') || symbolColor.startsWith('rgb')) {
            symbolColor = isDark ? '#8E9BAE' : '#0F172A';
          }

          window.electronAPI.setTitleBarOverlay({
            color: bgPrimary,
            symbolColor: symbolColor,
            height: 32
          });
        }
      } catch (err) {
        console.warn('Failed to update titleBarOverlay:', err);
      }
    }

    if (!isPreview) {
      this.activeTheme = theme;
      localStorage.setItem(this.storageKeyActive, theme.id);
    }

    // Dispatch event for other modules (e.g. 3D Scene background color sync)
    window.dispatchEvent(new CustomEvent('zs:theme-changed', { detail: { theme, isPreview } }));
  }

  exportTheme(themeId) {
    const theme = this.getThemeById(themeId);
    if (!theme) return;
    const exportData = {
      zsThemeVersion: 1,
      id: theme.id,
      name: theme.name,
      subtitle: theme.subtitle || 'Пользовательская тема',
      isDark: theme.isDark !== false,
      palette: theme.palette || [
        theme.colors['--bg-primary'] || '#090B10',
        theme.colors['--bg-secondary'] || '#101422',
        theme.colors['--accent-plumbob'] || '#00FF99',
        theme.colors['--accent-cyan'] || '#00E5FF'
      ],
      colors: theme.colors
    };

    const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `theme_${theme.name.toLowerCase().replace(/[^a-z0-9а-яё]/gi, '_')}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  importTheme(jsonString) {
    try {
      const data = typeof jsonString === 'string' ? JSON.parse(jsonString) : jsonString;
      if (!data || !data.colors || !data.name) {
        throw new Error('Файл темы не содержит необходимых полей (name, colors)');
      }
      const newId = 'custom_' + Date.now();
      const customTheme = {
        id: newId,
        name: data.name + ' (Импорт)',
        subtitle: data.subtitle || 'Импортированная тема',
        isDark: data.isDark !== false,
        palette: data.palette || ['#090B10', '#101422', '#00FF99', '#00E5FF'],
        colors: data.colors,
        isCustom: true
      };
      this.saveCustomTheme(customTheme);
      this.applyTheme(newId);
      return customTheme;
    } catch (e) {
      console.error('Import error:', e);
      throw e;
    }
  }

  init() {
    const activeId = this.getActiveThemeId();
    this.applyTheme(activeId);
  }
}

// Global instance
window.themeManager = new ThemeManager();

// Immediate execution before DOM to avoid theme flicker
(function () {
  try {
    const savedId = localStorage.getItem('zs_active_theme_id') || 'default';
    const customListStr = localStorage.getItem('zs_custom_themes_list');
    const customList = customListStr ? JSON.parse(customListStr) : [];
    const all = [...BUILTIN_THEMES, ...customList];
    const th = all.find(t => t.id === savedId) || BUILTIN_THEMES[0];
    if (th && th.colors) {
      const root = document.documentElement;
      for (const [prop, val] of Object.entries(th.colors)) {
        root.style.setProperty(prop, val);
      }
      if (th.isDark === false) {
        root.classList.add('theme-light');
      } else {
        root.classList.add('theme-dark');
      }
      if (window.electronAPI && typeof window.electronAPI.setTitleBarOverlay === 'function') {
        const isDark = th.isDark !== false;
        window.electronAPI.setTitleBarOverlay({
          color: isDark ? (th.colors['--bg-primary'] || '#090B10') : '#ffffff',
          symbolColor: isDark ? (th.colors['--text-muted'] || '#8E9BAE') : '#0F172A',
          height: 32
        });
      }
    }
  } catch (e) { }
})();

// Ensure titleBarOverlay and initial theme sync once DOM is ready
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => {
    window.themeManager.init();
  });
} else {
  window.themeManager.init();
}
