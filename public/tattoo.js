const onTattooDomReady = (fn) => (document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', fn) : fn());
let tattooScene, tattooCamera, tattooRenderer, tattooControls;
let tattooFabricCanvas;
let tattooMesh = null;
let tattooMaterial = null;
let tattooTexture = null;
let tattooUpperTexture = null;
let tattooRaycaster = new THREE.Raycaster();
let tattooMouse = new THREE.Vector2();
let tattooBaseWidth = 1024;
let tattooBaseHeight = 2048;
let currentTattooZoom = 1;
let currentTattooPanX = 0;
let currentTattooPanY = 0;
let tattooOverlayMode = 'new'; // 'new' or 'settings'

let tattooAmbientLight = null;
let tattooMainLight = null;
let tattooFillLight = null;
let tattooRimLight = null;
let tattooUseGlobalShadows = true;
let tattooBgIndex = 0;
const tattooBgStyles = [
  'radial-gradient(circle at center, #1C2438 0%, #090C14 100%)',
  'radial-gradient(circle at center, #252A34 0%, #12141A 100%)',
  'radial-gradient(circle at center, #2C1930 0%, #0D0810 100%)',
  '#05070C',
  'radial-gradient(circle at center, #F5EBE1 0%, #D9C8B5 100%)',
  'radial-gradient(circle at center, #FFFFFF 0%, #E2E8F0 100%)'
];
const tattooBgHexValues = ['#1c2438', '#252a34', '#2c1930', '#05070c', '#f5ebe1', '#ffffff'];
let tattooLightingLevel = parseInt(localStorage.getItem('tattoo_3d_lighting_level') || '0', 10);

function updateTattooBgColorDisplay(customColor = null) {
  const wrapper = document.getElementById('tattoo3DWrapper');
  const square = document.getElementById('btnTattooBgColorSquare');
  const picker = document.getElementById('tattooBgColorPicker');
  const activeColor = customColor || localStorage.getItem('tattoo_3d_custom_bg') || tattooBgStyles[tattooBgIndex];
  if (wrapper) wrapper.style.background = activeColor;
  if (square) square.style.background = activeColor;
  if (picker) {
    if (customColor && customColor.startsWith('#')) {
      picker.value = customColor;
    } else {
      const savedCustom = localStorage.getItem('tattoo_3d_custom_bg');
      if (savedCustom && savedCustom.startsWith('#')) {
        picker.value = savedCustom;
      } else if (tattooBgHexValues[tattooBgIndex]) {
        picker.value = tattooBgHexValues[tattooBgIndex];
      }
    }
  }
}

let tattooHistory = [];
let tattooHistoryIndex = -1;
let isTattooHistoryAction = false;
let tattooCurrentMode = '2D'; // '2D' or '3D'
let tattooCurrentTool = 'move';

// 3D Projection state
let tattooProjectorMesh = null;
let tattooTransformControls = null;
let tattooProjectionTexture = null;
let tattooBakerMaterial = null;
let tattooProjectionType = 0; // 0=Planar, 1=Cylindrical

// History descriptions
let tattooActionDescriptions = [];

function saveTattooHistory(desc) {
  if (isTattooHistoryAction || !tattooFabricCanvas) return;
  // If we are not at the end of history, truncate it
  if (tattooHistoryIndex < tattooHistory.length - 1) {
    tattooHistory = tattooHistory.slice(0, tattooHistoryIndex + 1);
    tattooActionDescriptions = tattooActionDescriptions.slice(0, tattooHistoryIndex + 1);
  }
  tattooHistory.push(JSON.stringify(tattooFabricCanvas));
  tattooActionDescriptions.push(desc || (window.t ? window.t('tattoo.hist_change') : 'Изменение'));
  if (tattooHistory.length > 50) {
    tattooHistory.shift(); // keep last 50
    tattooActionDescriptions.shift();
  }
  tattooHistoryIndex = tattooHistory.length - 1;
  renderHistoryUI();
}

function renderHistoryUI() {
  const container = document.getElementById('tattooHistoryList');
  if(!container) return;
  container.innerHTML = '';
  
  for(let i=0; i<tattooHistory.length; i++) {
    const div = document.createElement('div');
    div.style.padding = '4px 8px';
    div.style.fontSize = '12px';
    div.style.cursor = 'pointer';
    div.style.borderRadius = '4px';
    div.textContent = tattooActionDescriptions[i];
    if(i === tattooHistoryIndex) {
      div.style.background = 'var(--accent-cyan)';
      div.style.color = '#000';
    } else if(i > tattooHistoryIndex) {
      div.style.color = 'var(--text-muted)';
    } else {
      div.style.color = '#fff';
      div.addEventListener('mouseenter', () => div.style.background = 'var(--bg-primary)');
      div.addEventListener('mouseleave', () => div.style.background = 'transparent');
    }
    
    div.onclick = () => {
      jumpToTattooHistory(i);
    };
    container.appendChild(div);
  }
  // Scroll to active
  const activeDiv = container.children[tattooHistoryIndex];
  if(activeDiv) activeDiv.scrollIntoView({block: 'nearest'});
}

function jumpToTattooHistory(index) {
  if(index >= 0 && index < tattooHistory.length && index !== tattooHistoryIndex) {
    isTattooHistoryAction = true;
    tattooHistoryIndex = index;
    tattooFabricCanvas.loadFromJSON(tattooHistory[tattooHistoryIndex], () => {
      tattooFabricCanvas.renderAll();
      renderLayersUI();
      renderHistoryUI();
      if (tattooTexture) tattooTexture.needsUpdate = true;
      isTattooHistoryAction = false;
    });
  }
}

function tattooUndo() {
  jumpToTattooHistory(tattooHistoryIndex - 1);
}

function tattooRedo() {
  jumpToTattooHistory(tattooHistoryIndex + 1);
}

function renderLayersUI() {
  const container = document.getElementById('tattooLayersList');
  if(!container || !tattooFabricCanvas) return;
  container.innerHTML = '';
  
  const objects = tattooFabricCanvas.getObjects();
  const activeObj = tattooFabricCanvas.getActiveObject();
  
  const opacityInput = document.getElementById('tattooLayerOpacity');
  const opacityVal = document.getElementById('valLayerOpacity');
  if(activeObj) {
    const op = Math.round((activeObj.opacity !== undefined ? activeObj.opacity : 1) * 100);
    if(opacityInput) opacityInput.value = op;
    if(opacityVal) opacityVal.textContent = op + '%';
    if(opacityInput) opacityInput.disabled = false;
  } else {
    if(opacityInput) opacityInput.value = 100;
    if(opacityVal) opacityVal.textContent = '100%';
    if(opacityInput) opacityInput.disabled = true;
  }
  
  for(let i = objects.length - 1; i >= 0; i--) {
    const obj = objects[i];
    const div = document.createElement('div');
    div.style.display = 'flex';
    div.style.alignItems = 'center';
    div.style.padding = '4px 8px';
    div.style.background = obj === activeObj ? 'rgba(0,255,153,0.1)' : 'transparent';
    div.style.border = obj === activeObj ? '1px solid var(--accent-plumbob)' : '1px solid transparent';
    div.style.borderRadius = '4px';
    div.style.cursor = 'pointer';
    div.style.gap = '8px';
    
    const lockIcon = document.createElement('span');
    lockIcon.innerHTML = obj.selectable === false ? '🔒' : '🔓';
    lockIcon.style.fontSize = '12px';
    lockIcon.style.cursor = 'pointer';
    lockIcon.onclick = (e) => {
      e.stopPropagation();
      obj.selectable = !obj.selectable;
      obj.evented = obj.selectable;
      if (!obj.selectable && tattooFabricCanvas.getActiveObject() === obj) {
        tattooFabricCanvas.discardActiveObject();
      }
      tattooFabricCanvas.renderAll();
      renderLayersUI();
    };
    div.appendChild(lockIcon);

    const eyeIcon = document.createElement('span');
    eyeIcon.innerHTML = obj.visible !== false ? '👁️' : '🙈';
    eyeIcon.style.fontSize = '12px';
    eyeIcon.style.cursor = 'pointer';
    eyeIcon.onclick = (e) => {
      e.stopPropagation();
      obj.visible = !obj.visible;
      tattooFabricCanvas.renderAll();
      renderLayersUI();
    };
    div.appendChild(eyeIcon);
    
    const icon = document.createElement('span');
    if(obj.type === 'image') icon.textContent = '🖼️';
    else if(obj.type === 'i-text' || obj.type === 'text') icon.textContent = 'T';
    else if(obj.type === 'path') icon.textContent = '〰️';
    else icon.textContent = '⏹';
    div.appendChild(icon);
    
    const name = document.createElement('span');
    name.style.flex = '1';
    name.style.fontSize = '12px';
    name.style.overflow = 'hidden';
    name.style.textOverflow = 'ellipsis';
    name.style.whiteSpace = 'nowrap';
    name.textContent = obj.name || (obj.type === 'path' ? 'Линия' : obj.type);
    if (obj.sourceMode) {
      name.textContent += ` (${obj.sourceMode})`;
    }
    div.appendChild(name);
    
    const opSpan = document.createElement('span');
    opSpan.style.fontSize = '10px';
    opSpan.style.color = 'var(--text-muted)';
    opSpan.textContent = Math.round((obj.opacity !== undefined ? obj.opacity : 1) * 100) + '%';
    div.appendChild(opSpan);
    
    div.onclick = () => {
      if (obj.selectable !== false) {
        tattooFabricCanvas.setActiveObject(obj);
        tattooFabricCanvas.renderAll();
        renderLayersUI();
      }
    };
    
    div.oncontextmenu = (e) => {
      e.preventDefault();
      if (obj.selectable !== false) {
        tattooFabricCanvas.setActiveObject(obj);
        renderLayersUI();
      }
      showLayerContextMenu(e.clientX, e.clientY, obj);
    };

    div.draggable = true;
    div.ondragstart = (e) => { e.dataTransfer.setData('text/plain', i.toString()); };
    div.ondragover = (e) => { e.preventDefault(); div.style.borderTop = '2px solid var(--accent-plumbob)'; };
    div.ondragleave = (e) => { div.style.borderTop = obj === activeObj ? '1px solid var(--accent-plumbob)' : '1px solid transparent'; };
    div.ondrop = (e) => {
      e.preventDefault();
      const fromIndex = parseInt(e.dataTransfer.getData('text/plain'));
      const toIndex = i;
      if(fromIndex !== toIndex) {
        const targetObj = objects[fromIndex];
        targetObj.moveTo(toIndex);
        if (!isTattooHistoryAction) saveTattooHistory(window.t ? window.t('tattoo.hist_layer_order') : 'Изменен порядок слоев');
        renderLayersUI();
      }
    };
    
    container.appendChild(div);
  }
}

// Layer Management Functions
function moveTattooLayerUp() {
  const activeObj = tattooFabricCanvas.getActiveObject();
  if (!activeObj) return;
  activeObj.bringForward();
  if (!isTattooHistoryAction) saveTattooHistory(window.t ? window.t('tattoo.hist_layer_up') : 'Слой вверх');
  renderLayersUI();
}
function moveTattooLayerDown() {
  const activeObj = tattooFabricCanvas.getActiveObject();
  if (!activeObj) return;
  activeObj.sendBackwards();
  if (!isTattooHistoryAction) saveTattooHistory(window.t ? window.t('tattoo.hist_layer_down') : 'Слой вниз');
  renderLayersUI();
}
function deleteSelectedTattooLayer() {
  const activeObj = tattooFabricCanvas.getActiveObject();
  if (activeObj) {
    if (activeObj.isEditing) return; // Don't delete if user is typing text
    tattooFabricCanvas.remove(activeObj);
    // History is saved in object:removed handler
  }
}

// Context Menu Logic
let currentContextMenuLayer = null;

function showLayerContextMenu(x, y, obj) {
  currentContextMenuLayer = obj;
  const menu = document.getElementById('tattooLayerContextMenu');
  const lockItem = document.getElementById('contextMenuLock');
  if (menu) {
    if (lockItem) {
      lockItem.textContent = obj.selectable === false 
        ? (window.t ? window.t('tattoo_layer_ctx.unlock') : 'Разблокировать слой') 
        : (window.t ? window.t('tattoo_layer_ctx.lock') : 'Заблокировать слой');
    }
    menu.style.display = 'block';
    menu.style.left = x + 'px';
    menu.style.top = y + 'px';
  }
}

document.addEventListener('click', () => {
  const menu = document.getElementById('tattooLayerContextMenu');
  if (menu) menu.style.display = 'none';
});

window.handleLayerContextMenu = function(action) {
  const obj = currentContextMenuLayer;
  if (action === 'new') {
    const rect = new fabric.Rect({
      left: tattooBaseWidth/2 - 50, top: tattooBaseHeight/2 - 50, width: 100, height: 100, fill: '#cccccc'
    });
    rect.name = window.t ? window.t('tattoo.hist_new_layer') : 'Новый слой';
    tattooFabricCanvas.add(rect);
    tattooFabricCanvas.setActiveObject(rect);
    if(!isTattooHistoryAction) saveTattooHistory(window.t ? window.t('tattoo.hist_new_layer') : 'Новый слой');
  } else if (action === 'rename' && obj) {
    const promptMsg = window.t ? window.t('tattoo_layer_ctx.rename_prompt') : 'Введите новое имя слоя:';
    const newName = prompt(promptMsg, obj.name || '');
    if (newName !== null) {
      obj.name = newName;
      renderLayersUI();
    }
  } else if (action === 'lock' && obj) {
    obj.selectable = !obj.selectable;
    obj.evented = obj.selectable;
    if (!obj.selectable && tattooFabricCanvas.getActiveObject() === obj) {
      tattooFabricCanvas.discardActiveObject();
    }
    tattooFabricCanvas.renderAll();
    renderLayersUI();
  } else if (action === 'copy' && obj) {
    obj.clone((cloned) => {
      window.tattooClipboard = cloned;
    });
  } else if (action === 'paste' && window.tattooClipboard) {
    window.tattooClipboard.clone((cloned) => {
      tattooFabricCanvas.add(cloned);
      tattooFabricCanvas.setActiveObject(cloned);
      if(!isTattooHistoryAction) saveTattooHistory(window.t ? window.t('tattoo.hist_paste_layer') : 'Вставлен слой');
    });
  } else if (action === 'delete' && obj) {
    tattooFabricCanvas.remove(obj);
  }
};

document.getElementById('tattooLayerOpacity').addEventListener('input', (e) => {
  const val = e.target.value;
  document.getElementById('valLayerOpacity').textContent = val + '%';
  const activeObj = tattooFabricCanvas.getActiveObject();
  if(activeObj) {
    activeObj.set('opacity', val / 100);
    tattooFabricCanvas.renderAll();
  }
});
document.getElementById('tattooLayerOpacity').addEventListener('change', () => {
  if(!isTattooHistoryAction) saveTattooHistory(window.t ? window.t('tattoo.hist_opacity') : 'Изменена прозрачность');
});

function setTattooMode(mode) {
  tattooCurrentMode = mode;
  const btnToggle = document.getElementById('btnModeToggle');
  if (btnToggle) {
    if (mode === '3D') {
      btnToggle.textContent = window.t ? window.t('tattoo.mode_3d') : '3D Режим';
      btnToggle.style.color = '#4ade80';
      btnToggle.style.borderColor = '#4ade80';
      btnToggle.style.textShadow = '0 0 5px rgba(74,222,128,0.5)';
      btnToggle.style.boxShadow = '0 0 8px rgba(74,222,128,0.3)';
    } else {
      btnToggle.textContent = window.t ? window.t('tattoo.mode_2d') : '2D Режим';
      btnToggle.style.color = '#ffffff';
      btnToggle.style.borderColor = 'rgba(255,255,255,0.5)';
      btnToggle.style.textShadow = '0 0 5px rgba(255,255,255,0.5)';
      btnToggle.style.boxShadow = '0 0 8px rgba(255,255,255,0.3)';
    }
  }
  
  // Enable/disable fabric canvas interactivity based on mode using pointer-events
  const wrapper2D = document.getElementById('tattooCanvasWrapper');
  if (wrapper2D) {
    wrapper2D.style.pointerEvents = (mode === '2D') ? 'auto' : 'none';
    if (mode === '3D') {
      wrapper2D.style.opacity = '0.5'; // Visual feedback that 2D is inactive
    } else {
      wrapper2D.style.opacity = '1';
      // Hide projector if leaving 3D
      if (tattooProjectorMesh) tattooProjectorMesh.visible = false;
      if (tattooTransformControls) {
        tattooTransformControls.visible = false;
        tattooTransformControls.enabled = false;
      }
      const bakeBtn = document.getElementById('tattooBakeSection');
      if (bakeBtn) bakeBtn.style.display = 'none';
      
      // Clear projection shader to avoid ghosting
      tattooProjectionTexture = null;
      if (tattooMesh) {
        tattooMesh.traverse((child) => {
          if (child.isMesh && child.userData.shader) {
            child.userData.shader.uniforms.projectionTexture.value = null;
          }
        });
      }
    }
  }
}

function setProjectorMode(mode) {
  if (tattooTransformControls) {
    tattooTransformControls.setMode(mode);
  }
}

function updateProjectionType() {
  tattooProjectionType = parseInt(document.getElementById('tattooProjType').value, 10);
}

function transformProjector(action) {
  if (!tattooProjectorMesh || !tattooProjectorMesh.visible) return;
  
  if (action === 'flipH') {
    tattooProjectorMesh.scale.x *= -1;
  } else if (action === 'flipV') {
    tattooProjectorMesh.scale.y *= -1;
  } else if (action === 'rotL') {
    tattooProjectorMesh.rotateZ(Math.PI / 2);
  } else if (action === 'rotR') {
    tattooProjectorMesh.rotateZ(-Math.PI / 2);
  } else if (action === 'scaleUp') {
    tattooProjectorMesh.scale.multiplyScalar(1.25);
  } else if (action === 'scaleDown') {
    tattooProjectorMesh.scale.multiplyScalar(0.8);
  }
  
  if (tattooTransformControls) {
    tattooTransformControls.update();
  }
}

function updateTattooLayerList() {
  const container = document.getElementById('tattooLayerList');
  if(!container || !tattooFabricCanvas) return;
  container.innerHTML = '';
  
  const objects = tattooFabricCanvas.getObjects();
  [...objects].reverse().forEach((obj, idx) => {
    if (obj.isType('image') && !obj.selectable) return; // skip background
    
    const actualIdx = objects.length - 1 - idx;
    
    const item = document.createElement('div');
    item.style.padding = '8px';
    item.style.marginBottom = '4px';
    item.style.background = (tattooFabricCanvas.getActiveObject() === obj) ? 'rgba(255,255,255,0.1)' : 'transparent';
    item.style.borderRadius = '4px';
    item.style.display = 'flex';
    item.style.alignItems = 'center';
    item.style.cursor = 'pointer';
    
    const dragHandle = document.createElement('div');
    dragHandle.innerHTML = '⋮⋮';
    dragHandle.style.marginRight = '8px';
    dragHandle.style.color = 'var(--text-muted)';
    
    const nameSpan = document.createElement('div');
    nameSpan.style.flex = '1';
    let label = obj.name || obj.type;
    if (obj.sourceMode === '3D-Baked') label += ' (3D-Baked)';
    const opacityPct = Math.round((obj.opacity || 1) * 100);
    nameSpan.innerHTML = `<span style="font-size:12px;">${label}</span> <span style="font-size:10px; color:var(--text-muted); float:right;">${opacityPct}%</span>`;
    nameSpan.onclick = () => {
      tattooFabricCanvas.setActiveObject(obj);
      tattooFabricCanvas.renderAll();
      updateTattooLayerList();
    };
    
    const controls = document.createElement('div');
    controls.style.display = 'flex';
    controls.style.gap = '4px';
    controls.style.marginLeft = '8px';
    
    const upBtn = document.createElement('button');
    upBtn.className = 'icon-btn';
    upBtn.innerHTML = '↑';
    upBtn.onclick = (e) => { e.stopPropagation(); obj.bringForward(); saveTattooHistory(window.t ? window.t('tattoo.hist_layer_up') : 'Слой выше'); };
    
    const downBtn = document.createElement('button');
    downBtn.className = 'icon-btn';
    downBtn.innerHTML = '↓';
    downBtn.onclick = (e) => { e.stopPropagation(); obj.sendBackwards(); saveTattooHistory(window.t ? window.t('tattoo.hist_layer_down') : 'Слой ниже'); };
    
    const delBtn = document.createElement('button');
    delBtn.className = 'icon-btn';
    delBtn.style.color = '#ef4444';
    delBtn.innerHTML = '×';
    delBtn.onclick = (e) => { e.stopPropagation(); tattooFabricCanvas.remove(obj); saveTattooHistory(window.t ? window.t('tattoo.hist_layer_del') : 'Удален слой'); };
    
    controls.appendChild(upBtn);
    controls.appendChild(downBtn);
    controls.appendChild(delBtn);
    
    item.appendChild(dragHandle);
    item.appendChild(nameSpan);
    item.appendChild(controls);
    
    container.appendChild(item);
  });
}

function openTattooStudio() {
  if (typeof window.isFeatureEnabled === 'function' && !window.isFeatureEnabled('tattoo_studio')) {
    console.warn('[TattooStudio] Feature is not available in public edition.');
    return;
  }
  const modal = document.getElementById('tattooStudioModal');
  if (modal) {
    modal.style.display = 'flex';
  }
}
window.openTattooStudio = openTattooStudio;

function closeTattooStudio() {
  const modal = document.getElementById('tattooExitConfirmModal');
  if (modal) {
    modal.style.display = 'flex';
  }
}
window.closeTattooStudio = closeTattooStudio;

function confirmCloseTattooStudio() {
  const confirmModal = document.getElementById('tattooExitConfirmModal');
  if (confirmModal) confirmModal.style.display = 'none';
  const newConfirmModal = document.getElementById('tattooNewProjectConfirmModal');
  if (newConfirmModal) newConfirmModal.style.display = 'none';
  const studioModal = document.getElementById('tattooStudioModal');
  if (studioModal) studioModal.style.display = 'none';
  const settingsOverlay = document.getElementById('tattooSettingsOverlay');
  if (settingsOverlay) settingsOverlay.style.display = 'none';
}
window.confirmCloseTattooStudio = confirmCloseTattooStudio;

function openTattooNewProjectDialog() {
  tattooOverlayMode = 'new';
  const overlay = document.getElementById('tattooSettingsOverlay');
  const title = document.getElementById('tattooSettingsOverlayTitle');
  const subtitle = document.getElementById('tattooSettingsOverlaySubtitle');
  if (title) {
    title.setAttribute('data-i18n', 'tattoo.overlay_title_new');
    title.textContent = window.t ? window.t('tattoo.overlay_title_new') : 'Создать новую татуировку';
  }
  if (subtitle) {
    subtitle.setAttribute('data-i18n', 'tattoo.overlay_subtitle');
    subtitle.textContent = window.t ? window.t('tattoo.overlay_subtitle') : 'Выберите базовое разрешение холста';
  }
  if (overlay) overlay.style.display = 'flex';
}
window.openTattooNewProjectDialog = openTattooNewProjectDialog;

function openTattooCanvasSettings() {
  tattooOverlayMode = 'settings';
  const overlay = document.getElementById('tattooSettingsOverlay');
  const title = document.getElementById('tattooSettingsOverlayTitle');
  const subtitle = document.getElementById('tattooSettingsOverlaySubtitle');
  if (title) {
    title.setAttribute('data-i18n', 'tattoo.overlay_title_settings');
    title.textContent = window.t ? window.t('tattoo.overlay_title_settings') : 'Настройки холста';
  }
  if (subtitle) {
    subtitle.setAttribute('data-i18n', 'tattoo.overlay_subtitle_settings');
    subtitle.textContent = window.t ? window.t('tattoo.overlay_subtitle_settings') : 'Изменить базовое разрешение холста';
  }
  if (overlay) overlay.style.display = 'flex';
}
window.openTattooCanvasSettings = openTattooCanvasSettings;

function cancelTattooSettings() {
  const overlay = document.getElementById('tattooSettingsOverlay');
  if (tattooFabricCanvas) {
    if (overlay) overlay.style.display = 'none';
  } else {
    closeTattooStudio();
  }
}
window.cancelTattooSettings = cancelTattooSettings;

function requestNewTattooProject() {
  if (!tattooFabricCanvas) {
    openTattooNewProjectDialog();
    return;
  }
  const hasObjects = tattooFabricCanvas.getObjects && tattooFabricCanvas.getObjects().length > 0;
  if (hasObjects) {
    const modal = document.getElementById('tattooNewProjectConfirmModal');
    if (modal) {
      modal.style.display = 'flex';
      return;
    }
  }
  openTattooNewProjectDialog();
}
window.requestNewTattooProject = requestNewTattooProject;

function confirmNewTattooProject() {
  const modal = document.getElementById('tattooNewProjectConfirmModal');
  if (modal) modal.style.display = 'none';
  openTattooNewProjectDialog();
}
window.confirmNewTattooProject = confirmNewTattooProject;

function resetTattooToCleanCanvas(width, height) {
  if (!tattooFabricCanvas) {
    initTattooCanvas(width, height);
    return;
  }
  
  tattooBaseWidth = width;
  tattooBaseHeight = height;
  
  if (typeof tattooFabricCanvas.discardActiveObject === 'function') {
    tattooFabricCanvas.discardActiveObject();
  }
  tattooFabricCanvas.clear();
  tattooFabricCanvas.setWidth(width);
  tattooFabricCanvas.setHeight(height);
  
  currentTattooZoom = 1;
  currentTattooPanX = 0;
  currentTattooPanY = 0;
  if (typeof window.updateCanvasScale === 'function') {
    window.updateCanvasScale();
  }
  
  tattooHistory = [];
  tattooActionDescriptions = [];
  tattooHistoryIndex = -1;
  saveTattooHistory(window.t ? window.t('tattoo.hist_new_canvas') : 'Новый холст');
  
  if (typeof renderLayersUI === 'function') {
    renderLayersUI();
  }
  
  if (tattooProjectorMesh) {
    tattooProjectorMesh.visible = false;
  }
  if (tattooTransformControls) {
    tattooTransformControls.detach();
  }
  
  if (typeof setTattooTool === 'function') {
    setTattooTool('move');
  }
  const textSettings = document.getElementById('tattooTextSettings');
  if (textSettings) textSettings.style.display = 'none';
  
  const sizeDisplay = document.getElementById('tattooCanvasSizeDisplay');
  if (sizeDisplay) {
    sizeDisplay.textContent = `${width}x${height}px`;
  }
  
  tattooFabricCanvas.renderAll();
  if (tattooTexture) tattooTexture.needsUpdate = true;
  if (tattooUpperTexture) tattooUpperTexture.needsUpdate = true;
}
window.resetTattooToCleanCanvas = resetTattooToCleanCanvas;

function resizeTattooCanvas(width, height) {
  if (!tattooFabricCanvas) return;
  if (tattooBaseWidth === width && tattooBaseHeight === height) return;
  
  const scaleX = width / tattooBaseWidth;
  const scaleY = height / tattooBaseHeight;
  
  const objs = tattooFabricCanvas.getObjects();
  objs.forEach(obj => {
    obj.left = (obj.left || 0) * scaleX;
    obj.top = (obj.top || 0) * scaleY;
    obj.scaleX = (obj.scaleX || 1) * scaleX;
    obj.scaleY = (obj.scaleY || 1) * scaleY;
    obj.setCoords();
  });
  
  tattooBaseWidth = width;
  tattooBaseHeight = height;
  tattooFabricCanvas.setWidth(width);
  tattooFabricCanvas.setHeight(height);
  
  const sizeDisplay = document.getElementById('tattooCanvasSizeDisplay');
  if (sizeDisplay) {
    sizeDisplay.textContent = `${width}x${height}px`;
  }
  
  if (typeof window.updateCanvasScale === 'function') {
    window.updateCanvasScale();
  }
  
  tattooFabricCanvas.renderAll();
  if (tattooTexture) tattooTexture.needsUpdate = true;
  if (tattooUpperTexture) tattooUpperTexture.needsUpdate = true;
  
  saveTattooHistory(window.t ? window.t('tattoo.hist_resize_canvas') : 'Изменение размера холста');
  if (typeof renderLayersUI === 'function') {
    renderLayersUI();
  }
}
window.resizeTattooCanvas = resizeTattooCanvas;

function selectTattooResolution(width, height) {
  const overlay = document.getElementById('tattooSettingsOverlay');
  if (overlay) overlay.style.display = 'none';

  if (!tattooFabricCanvas) {
    initTattooCanvas(width, height);
    return;
  }

  if (tattooOverlayMode === 'settings') {
    resizeTattooCanvas(width, height);
  } else {
    resetTattooToCleanCanvas(width, height);
  }
}
window.selectTattooResolution = selectTattooResolution;

function initTattooCanvas(width, height) {
  tattooBaseWidth = width;
  tattooBaseHeight = height;
  document.getElementById('tattooSettingsOverlay').style.display = 'none';
  const sizeDisplay = document.getElementById('tattooCanvasSizeDisplay');
  if (sizeDisplay) {
    sizeDisplay.textContent = `${width}x${height}px`;
  }
  
  if (!tattooFabricCanvas) {
    const canvasElement = document.getElementById('tattooFabricCanvas');
    // Set actual canvas size
    tattooFabricCanvas = new fabric.Canvas(canvasElement, {
      width: width,
      height: height,
      isDrawingMode: false,
      preserveObjectStacking: true
    });
    
    currentTattooZoom = 1;
    currentTattooPanX = 0;
    currentTattooPanY = 0;

    // Zoom/pan the fabric wrapper to fit the split view
    function updateCanvasScale() {
      const wrapper = document.getElementById('tattooCanvasWrapper');
      const fabricWrap = document.getElementById('tattooFabricWrapper');
      if (!wrapper || !fabricWrap) return;
      
      const baseScale = Math.min((wrapper.clientWidth - 40) / tattooBaseWidth, (wrapper.clientHeight - 40) / tattooBaseHeight);
      const finalScale = baseScale * currentTattooZoom;
      
      fabricWrap.style.width = tattooBaseWidth + 'px';
      fabricWrap.style.height = tattooBaseHeight + 'px';
      // Apply base scale and user pan/zoom
      fabricWrap.style.transform = `translate(${currentTattooPanX}px, ${currentTattooPanY}px) scale(${finalScale})`;
      fabricWrap.style.transformOrigin = 'center center';
    }
    window.updateCanvasScale = updateCanvasScale;
    
    // Initial scale
    updateCanvasScale();
    
    // Attach to global resize handler
    window.addEventListener('resize', updateCanvasScale);



    window.zoomTattooCanvas = function(delta) {
      if (!tattooFabricCanvas) return;
      let newZoom = currentTattooZoom * delta;
      if (newZoom > 20) newZoom = 20;
      if (newZoom < 0.5) newZoom = 0.5;
      currentTattooZoom = newZoom;
      updateCanvasScale();
    };

    tattooFabricCanvas.on('mouse:wheel', function(opt) {
      if (opt.e.altKey) {
        const delta = opt.e.deltaY;
        const zoomDelta = 0.999 ** delta;
        let newZoom = currentTattooZoom * zoomDelta;
        if (newZoom > 20) newZoom = 20;
        if (newZoom < 0.5) newZoom = 0.5;
        
        const scaleChange = newZoom / currentTattooZoom;
        
        const wrapper = document.getElementById('tattooCanvasWrapper');
        const wrapperRect = wrapper.getBoundingClientRect();
        const mouseX = opt.e.clientX - (wrapperRect.left + wrapperRect.width / 2);
        const mouseY = opt.e.clientY - (wrapperRect.top + wrapperRect.height / 2);
        
        currentTattooPanX = mouseX - (mouseX - currentTattooPanX) * scaleChange;
        currentTattooPanY = mouseY - (mouseY - currentTattooPanY) * scaleChange;
        
        currentTattooZoom = newZoom;
        updateCanvasScale();
        
        opt.e.preventDefault();
        opt.e.stopPropagation();
      }
    });

    let isPanning2D = false;
    let lastPanX, lastPanY;
    let isButtonPanning = false;
    
    window.startTattooButtonPan = function(e) {
      isButtonPanning = true;
      lastPanX = e.clientX;
      lastPanY = e.clientY;
      document.body.style.cursor = 'grabbing';
      e.preventDefault();
    };

    window.addEventListener('mousemove', (e) => {
      if (isButtonPanning) {
        currentTattooPanX += e.clientX - lastPanX;
        currentTattooPanY += e.clientY - lastPanY;
        lastPanX = e.clientX;
        lastPanY = e.clientY;
        updateCanvasScale();
      }
    });

    tattooFabricCanvas.on('mouse:down', function(opt) {
      if (opt.e.ctrlKey || opt.e.metaKey || opt.e.button === 1 || tattooCurrentTool === 'pan') {
        isPanning2D = true;
        window.isPanning2D = true;
        tattooFabricCanvas.selection = false;
        if (opt.target) tattooFabricCanvas.discardActiveObject();
        lastPanX = opt.e.clientX;
        lastPanY = opt.e.clientY;
        tattooFabricCanvas.defaultCursor = 'grabbing';

        // Abort and clear any active drawing points immediately
        tattooFabricCanvas._isCurrentlyDrawing = false;
        if (tattooFabricCanvas.freeDrawingBrush) {
          if (tattooFabricCanvas.freeDrawingBrush._points) {
            tattooFabricCanvas.freeDrawingBrush._points = [];
          }
          if (typeof tattooFabricCanvas.freeDrawingBrush._reset === 'function') {
            tattooFabricCanvas.freeDrawingBrush._reset();
          }
        }
        tattooFabricCanvas.clearContext(tattooFabricCanvas.contextTop);

        if (tattooFabricCanvas.isDrawingMode) {
          tattooFabricCanvas.isDrawingMode = false;
          tattooFabricCanvas._wasDrawingMode = true;
        }
      }
    });

    tattooFabricCanvas.on('mouse:move', function(opt) {
      if (isPanning2D) {
        currentTattooPanX += opt.e.clientX - lastPanX;
        currentTattooPanY += opt.e.clientY - lastPanY;
        lastPanX = opt.e.clientX;
        lastPanY = opt.e.clientY;
        updateCanvasScale();
        return;
      }

      if (tattooFabricCanvas.isDrawingMode) {
        if (tattooUpperTexture) tattooUpperTexture.needsUpdate = true;
        if (tattooTexture) tattooTexture.needsUpdate = true;
      }
    });

    tattooFabricCanvas.on('mouse:up', function(opt) {
      if (isPanning2D) {
        isPanning2D = false;
        window.isPanning2D = false;

        // Clear any accidental brush drawing or points created
        tattooFabricCanvas._isCurrentlyDrawing = false;
        if (tattooFabricCanvas.freeDrawingBrush) {
          if (tattooFabricCanvas.freeDrawingBrush._points) {
            tattooFabricCanvas.freeDrawingBrush._points = [];
          }
          if (typeof tattooFabricCanvas.freeDrawingBrush._reset === 'function') {
            tattooFabricCanvas.freeDrawingBrush._reset();
          }
        }
        tattooFabricCanvas.clearContext(tattooFabricCanvas.contextTop);

        if (tattooCurrentTool === 'pan' || opt.e.ctrlKey || opt.e.metaKey) {
          tattooFabricCanvas.defaultCursor = 'grab';
        } else {
          tattooFabricCanvas.defaultCursor = 'default';
          tattooFabricCanvas.selection = true;
        }
        if (tattooFabricCanvas._wasDrawingMode && tattooCurrentTool !== 'pan') {
          tattooFabricCanvas.isDrawingMode = true;
          tattooFabricCanvas._wasDrawingMode = false;
        }
      }
    });

    window.addEventListener('mouseup', () => {
      if (isButtonPanning) {
        isButtonPanning = false;
        document.body.style.cursor = '';
      }
    });

    // Load UV map as background for reference (not exported)
    setTattooBackground(document.getElementById('tattooGenderSelect').value);

    initTattoo3D();
    
    // Listen for gender change
    document.getElementById('tattooGenderSelect').addEventListener('change', (e) => {
      const gender = e.target.value;
      setTattooBackground(gender);
      loadTattooModel(gender);
    });

    // Save history on changes
    tattooFabricCanvas.on('object:added', (e) => {
      if(!isTattooHistoryAction) {
        if(e.target.type === 'path' || e.target.type === 'group') return; // Handled by path:created
        if(e.target.type === 'image') saveTattooHistory(window.t ? window.t('tattoo.hist_add_img') : 'Добавлено изображение');
        else if(e.target.type === 'i-text') saveTattooHistory(window.t ? window.t('tattoo.hist_add_text') : 'Добавлен текст');
        else if(e.target.type === 'rect' || e.target.type === 'circle') saveTattooHistory(window.t ? window.t('tattoo.hist_add_shape') : 'Добавлена фигура');
        else saveTattooHistory(window.t ? window.t('tattoo.hist_create_obj') : 'Создан объект');
        renderLayersUI();
      }
    });
    tattooFabricCanvas.on('object:modified', () => { if(!isTattooHistoryAction) saveTattooHistory(window.t ? window.t('tattoo.hist_mod_obj') : 'Изменен объект'); });
    tattooFabricCanvas.on('object:removed', () => { if(!isTattooHistoryAction) { saveTattooHistory(window.t ? window.t('tattoo.hist_layer_del') : 'Удален слой'); renderLayersUI(); } });
    tattooFabricCanvas.on('path:created', (e) => { 
      // If path was accidentally created during panning or when Ctrl/Cmd key was down, immediately discard it
      if (isPanning2D || window.isPanning2D || e.e?.ctrlKey || e.e?.metaKey || window.tattooCurrentTool === 'pan') {
        if (e.path) {
          tattooFabricCanvas.remove(e.path);
          tattooFabricCanvas.renderAll();
        }
        return;
      }

      const isEraser = tattooCurrentTool === 'eraser';
      const isDodge = tattooCurrentTool === 'dodge';
      const isBurn = tattooCurrentTool === 'burn';
      
      if (e.path) {
        if (isEraser) {
          e.path.set('globalCompositeOperation', 'destination-out');
        } else if (isDodge) {
          e.path.set('globalCompositeOperation', 'color-dodge');
        } else if (isBurn) {
          e.path.set('globalCompositeOperation', 'color-burn');
          e.path.set('stroke', '#000000');
        }
      }
      
      let mirrorH = false;
      let mirrorV = false;
      
      if (!isEraser) {
        mirrorH = document.getElementById('tattooBrushMirrorH')?.checked;
        mirrorV = document.getElementById('tattooBrushMirrorV')?.checked;
      }
      
      if (mirrorH || mirrorV) {
        const axisX = window.tattooStrokeStartPoint ? window.tattooStrokeStartPoint.x : tattooBaseWidth / 2;
        const axisY = window.tattooStrokeStartPoint ? window.tattooStrokeStartPoint.y : tattooBaseHeight / 2;

        e.path.clone((cloned) => {
          const sw = e.path.strokeWidth || 0;
          if (mirrorH) {
            cloned.set('flipX', !e.path.flipX);
            cloned.set('left', 2 * axisX - e.path.left - e.path.width - sw);
          }
          if (mirrorV) {
            cloned.set('flipY', !e.path.flipY);
            cloned.set('top', 2 * axisY - e.path.top - e.path.height - sw);
          }
          if (isEraser) cloned.set('globalCompositeOperation', 'destination-out');
          else if (isDodge) {
            cloned.set('globalCompositeOperation', 'color-dodge');
            cloned.set('stroke', '#ffffff');
          } else if (isBurn) {
            cloned.set('globalCompositeOperation', 'color-burn');
            cloned.set('stroke', '#000000');
          }
          tattooFabricCanvas.add(cloned);
          
          if (mirrorH && mirrorV) {
            e.path.clone((clonedBoth) => {
              const sw = e.path.strokeWidth || 0;
              clonedBoth.set('flipX', !e.path.flipX);
              clonedBoth.set('left', 2 * axisX - e.path.left - e.path.width - sw);
              clonedBoth.set('flipY', !e.path.flipY);
              clonedBoth.set('top', 2 * axisY - e.path.top - e.path.height - sw);
              if (isEraser) clonedBoth.set('globalCompositeOperation', 'destination-out');
              else if (isDodge) {
                clonedBoth.set('globalCompositeOperation', 'color-dodge');
                clonedBoth.set('stroke', '#ffffff');
              } else if (isBurn) {
                clonedBoth.set('globalCompositeOperation', 'color-burn');
                clonedBoth.set('stroke', '#000000');
              }
              tattooFabricCanvas.add(clonedBoth);
            });
          }
        });
      }

      if(!isTattooHistoryAction) { 
        saveTattooHistory(isEraser ? (window.t ? window.t('tattoo.hist_eraser') : 'Ластик') : (window.t ? window.t('tattoo.hist_brush') : 'Кисть')); 
        renderLayersUI(); 
      } 
    });
    
    tattooFabricCanvas.on('mouse:down', (e) => {
      if (tattooCurrentTool === 'eyedropper') {
        const pointer = tattooFabricCanvas.getPointer(e.e);
        const ctx = tattooFabricCanvas.getContext('2d');
        const pixel = ctx.getImageData(pointer.x, pointer.y, 1, 1).data;
        if (pixel[3] > 0) {
          const hex = "#" + ("000000" + ((pixel[0] << 16) | (pixel[1] << 8) | pixel[2]).toString(16)).slice(-6);
          setTattooBrushColor(hex);
        }
      }
    });

    // Save initial state
    saveTattooHistory(window.t ? window.t('tattoo.hist_new_canvas') : 'Новый холст');

    window.handleTattooSelection = function() {
      if (!tattooFabricCanvas) return;
      const activeObj = tattooFabricCanvas.getActiveObject();
      if (activeObj && activeObj.type === 'i-text') {
        document.getElementById('tattooTextSettings').style.display = 'block';
        document.getElementById('tattooFontSelect').value = activeObj.fontFamily || 'Arial';
        document.getElementById('tattooTextSize').value = activeObj.fontSize || 40;
        document.getElementById('tattooTextColor').value = activeObj.fill || '#000000';
        
        const isBold = activeObj.fontWeight === 'bold';
        const isItalic = activeObj.fontStyle === 'italic';
        
        document.getElementById('tattooTextBold').style.background = isBold ? 'rgba(255,255,255,0.2)' : 'transparent';
        document.getElementById('tattooTextItalic').style.background = isItalic ? 'rgba(255,255,255,0.2)' : 'transparent';
        
        const isVert = activeObj.text && activeObj.text.includes('\n');
        document.getElementById('btnTextHoriz').classList.toggle('active', !isVert);
        document.getElementById('btnTextVert').classList.toggle('active', isVert);
      } else {
        if (tattooCurrentTool !== 'text') {
           document.getElementById('tattooTextSettings').style.display = 'none';
        }
      }
      renderLayersUI();
    };

    tattooFabricCanvas.on('selection:created', window.handleTattooSelection);
    tattooFabricCanvas.on('selection:updated', window.handleTattooSelection);
    tattooFabricCanvas.on('selection:cleared', window.handleTattooSelection);

    tattooFabricCanvas.on('after:render', function() {
      if (tattooTexture) tattooTexture.needsUpdate = true;
    });
    
    // Brush settings handlers
    document.getElementById('tattooBrushSize').addEventListener('input', (e) => {
      document.getElementById('valBrushSize').textContent = e.target.value;
      updateBrushStyle();
    });
    document.getElementById('tattooBrushOpacity').addEventListener('input', (e) => {
      document.getElementById('valBrushOpacity').textContent = e.target.value + '%';
      updateBrushStyle();
    });
    document.getElementById('tattooBrushHardness').addEventListener('input', (e) => {
      document.getElementById('valBrushHardness').textContent = e.target.value + '%';
      updateBrushStyle();
    });
    document.getElementById('tattooBrushColor').addEventListener('input', (e) => {
      document.getElementById('tattooBrushColorHex').value = e.target.value;
      updateBrushStyle();
    });
    document.getElementById('tattooBrushColorHex').addEventListener('input', (e) => {
      document.getElementById('tattooBrushColor').value = e.target.value;
      updateBrushStyle();
    });

    // Eraser settings handlers
    document.getElementById('tattooEraserSize').addEventListener('input', (e) => {
      document.getElementById('valEraserSize').textContent = e.target.value;
      updateBrushStyle();
    });
    document.getElementById('tattooEraserOpacity').addEventListener('input', (e) => {
      document.getElementById('valEraserOpacity').textContent = e.target.value + '%';
      updateBrushStyle();
    });
    document.getElementById('tattooEraserHardness').addEventListener('input', (e) => {
      document.getElementById('valEraserHardness').textContent = e.target.value + '%';
      updateBrushStyle();
    });
  } else {
    resetTattooToCleanCanvas(width, height);
  }
}

function setTattooBackground(gender) {
  const gKey = (gender === 'Male' || gender === 'male') ? 'male' : 'female';
  const bgUrl = (typeof window.getMannequinSkinUrl === 'function')
    ? window.getMannequinSkinUrl(gKey)
    : (gKey === 'male' ? 'rig/skin/HumanSkinMale.webp' : 'rig/skin/HumanSkinFemale.webp');
  
  const container = tattooFabricCanvas.getElement().parentElement;
  if (container) {
    let bgDiv = document.getElementById('tattooBgDiv');
    if (!bgDiv) {
      bgDiv = document.createElement('div');
      bgDiv.id = 'tattooBgDiv';
      bgDiv.style.position = 'absolute';
      bgDiv.style.top = '0';
      bgDiv.style.left = '0';
      bgDiv.style.width = '100%';
      bgDiv.style.height = '100%';
      bgDiv.style.zIndex = '-1';
      bgDiv.style.opacity = '1.0';
      bgDiv.style.backgroundSize = '100% 100%';
      bgDiv.style.pointerEvents = 'none';
      container.insertBefore(bgDiv, container.firstChild);
    }
    bgDiv.style.backgroundImage = `url('${bgUrl}')`;
    tattooFabricCanvas.setBackgroundImage(null, tattooFabricCanvas.renderAll.bind(tattooFabricCanvas));
  }
}

let tattooCurrentPoseUrl = null;

function loadTattooModel(gender) {
  if (tattooMesh) {
    tattooScene.remove(tattooMesh);
    tattooMesh = null;
  }
  
  const gKey = (gender === 'Male' || gender === 'male') ? 'male' : 'female';
  const modelFile = (typeof window.getMannequinGlbUrl === 'function')
    ? window.getMannequinGlbUrl(gKey)
    : (gKey === 'male' ? 'rig/Man.glb' : 'rig/Woman.glb');
  const loader = new THREE.GLTFLoader();
  
  const bgUrl = (typeof window.getMannequinSkinUrl === 'function')
    ? window.getMannequinSkinUrl(gKey)
    : (gKey === 'male' ? 'rig/skin/HumanSkinMale.webp' : 'rig/skin/HumanSkinFemale.webp');
  const skinTex = new THREE.TextureLoader().load(bgUrl);
  skinTex.encoding = THREE.sRGBEncoding;
  skinTex.flipY = false;
  
  loader.load(modelFile, function(gltf) {
    tattooMesh = gltf.scene;

    // Save bind pose transforms for bones so we can reset poses
    tattooMesh.traverse((child) => {
      if (child.isBone) {
        child.userData.bindPosition = child.position.clone();
        child.userData.bindQuaternion = child.quaternion.clone();
        child.userData.bindScale = child.scale.clone();
      }
    });
    
    const meshes = [];
    tattooMesh.traverse((child) => {
      if (child.isMesh) {
        child.castShadow = true;
        child.receiveShadow = true;
        meshes.push(child);
      }
    });
    
    meshes.forEach((child) => {
      const searchableName = `${child.name || ''} ${child.material ? child.material.name : ''}`.toLowerCase();
      const excluded = /eye|teeth|tooth|tongue|lash|brow|hair|cloth|shoe|accessor/.test(searchableName);

      child.material = new THREE.MeshStandardMaterial({
        map: skinTex,
        color: 0xffffff,
        roughness: 0.6,
        metalness: 0.1,
        skinning: true,
        side: THREE.FrontSide
      });
      
      child.material.onBeforeCompile = (shader) => {
        shader.uniforms.projectorMatrix = { value: new THREE.Matrix4() };
        shader.uniforms.projectionTexture = { value: null };
        shader.uniforms.projectorForward = { value: new THREE.Vector3(0,0,-1) };
        shader.uniforms.projectionType = { value: 0 };
        
        shader.vertexShader = shader.vertexShader.replace(
          '#include <common>',
          `#include <common>
          uniform mat4 projectorMatrix;
          varying vec4 vProjectorCoords;
          varying float vProjectorDot;
          uniform vec3 projectorForward;`
        );
        shader.vertexShader = shader.vertexShader.replace(
          '#include <project_vertex>',
          `#include <project_vertex>
          vProjectorCoords = projectorMatrix * modelMatrix * vec4(transformed, 1.0);
          vec3 normalWorld = normalize(mat3(modelMatrix) * objectNormal);
          vProjectorDot = dot(normalWorld, -projectorForward);`
        );
        shader.fragmentShader = shader.fragmentShader.replace(
          '#include <common>',
          `#include <common>
          uniform sampler2D projectionTexture;
          uniform int projectionType;
          varying vec4 vProjectorCoords;
          varying float vProjectorDot;`
        );
        shader.fragmentShader = shader.fragmentShader.replace(
          '#include <map_fragment>',
          `#include <map_fragment>
          if (vProjectorCoords.w > 0.0) {
            vec3 localPos = vProjectorCoords.xyz / vProjectorCoords.w;
            
            if (projectionType == 1) {
              // Cylindrical Projection
              float angle = atan(localPos.x, localPos.z);
              float u = angle / (2.0 * 3.14159265) + 0.5;
              float v = localPos.y + 0.5;
              if (localPos.y >= -0.5 && localPos.y <= 0.5 && localPos.x >= -0.5 && localPos.x <= 0.5 && localPos.z >= -0.5 && localPos.z <= 0.5) {
                vec4 projColor = texture2D(projectionTexture, vec2(u, v));
                diffuseColor.rgb = mix(diffuseColor.rgb, projColor.rgb, projColor.a);
              }
            } else {
              // Planar Projection
              if (vProjectorDot > 0.0) {
                vec3 projCoords = localPos + 0.5;
                if (projCoords.x >= 0.0 && projCoords.x <= 1.0 && 
                    projCoords.y >= 0.0 && projCoords.y <= 1.0 && 
                    projCoords.z >= 0.0 && projCoords.z <= 1.0) {
                    vec4 projColor = texture2D(projectionTexture, projCoords.xy);
                    projColor.a *= smoothstep(0.0, 0.15, vProjectorDot);
                    diffuseColor.rgb = mix(diffuseColor.rgb, projColor.rgb, projColor.a);
                }
              }
            }
          }`
        );
        child.userData.shader = shader;
      };
      
      if (!excluded) {
        // overlay mesh for tattoo
        let overlayMesh;
        if (child.isSkinnedMesh) {
          overlayMesh = new THREE.SkinnedMesh(child.geometry, tattooMaterial);
          overlayMesh.bind(child.skeleton, child.bindMatrix);
        } else {
          overlayMesh = new THREE.Mesh(child.geometry, tattooMaterial);
          overlayMesh.position.copy(child.position);
          overlayMesh.rotation.copy(child.rotation);
          overlayMesh.scale.copy(child.scale);
        }
        overlayMesh.castShadow = false;
        overlayMesh.receiveShadow = true;
        child.add(overlayMesh);
      }
    });
    
    tattooScene.add(tattooMesh);

    // Reapply current pose if one was active
    if (tattooCurrentPoseUrl) {
      applyTattooPoseUrl(tattooCurrentPoseUrl);
    }
  });
}

window.addEventListener('zs:mannequin-settings-changed', () => {
  if (typeof tattooFabricCanvas !== 'undefined' && tattooFabricCanvas && tattooScene) {
    const isMaleActive = document.getElementById('tattooGenderMale') && document.getElementById('tattooGenderMale').classList.contains('active');
    const curG = isMaleActive ? 'Male' : 'Female';
    setTattooBackground(curG);
    loadTattooModel(curG);
  }
});

function initTattoo3D() {
  const wrapper = document.getElementById('tattoo3DWrapper');
  if(tattooRenderer) return; // already init

  tattooScene = new THREE.Scene();
  tattooCamera = new THREE.PerspectiveCamera(45, wrapper.clientWidth / wrapper.clientHeight, 0.1, 100);
  tattooCamera.position.set(0, 1.2, 2.6);
  
  tattooRenderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  tattooRenderer.setSize(wrapper.clientWidth, wrapper.clientHeight);
  tattooRenderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  tattooRenderer.shadowMap.enabled = tattooUseGlobalShadows;
  tattooRenderer.shadowMap.type = THREE.PCFSoftShadowMap;
  tattooRenderer.toneMapping = THREE.ACESFilmicToneMapping;
  tattooRenderer.toneMappingExposure = 1.05;
  wrapper.appendChild(tattooRenderer.domElement);
  
  // Set initial background style
  const savedBgIndex = localStorage.getItem('tattoo_3d_bg_index');
  const isLight = document.documentElement.classList.contains('theme-light');
  if (savedBgIndex !== null) {
    tattooBgIndex = parseInt(savedBgIndex, 10) % tattooBgStyles.length;
  } else if (isLight) {
    tattooBgIndex = 5;
  }
  updateTattooBgColorDisplay();

  window.addEventListener('zs:theme-changed', (e) => {
    const isL = e.detail && e.detail.theme && e.detail.theme.isDark === false;
    const wr = document.getElementById('tattoo3DWrapper');
    if (wr) {
      const saved = localStorage.getItem('tattoo_3d_bg_index');
      if (saved === null) {
        tattooBgIndex = isL ? 5 : 0;
        wr.style.background = tattooBgStyles[tattooBgIndex];
      }
    }
  });

  tattooControls = new THREE.OrbitControls(tattooCamera, tattooRenderer.domElement);
  tattooControls.enableDamping = true;
  tattooControls.dampingFactor = 0.05;
  tattooControls.target.set(0, 1.2, 0);
  
  tattooAmbientLight = new THREE.AmbientLight(0xffffff, 1.15);
  tattooScene.add(tattooAmbientLight);

  tattooMainLight = new THREE.DirectionalLight(0xfffaed, 0.75);
  tattooMainLight.position.set(2, 5, 4);
  tattooMainLight.castShadow = true;
  tattooMainLight.shadow.mapSize.width = 2048;
  tattooMainLight.shadow.mapSize.height = 2048;
  tattooMainLight.shadow.camera.near = 0.5;
  tattooMainLight.shadow.camera.far = 15;
  tattooMainLight.shadow.camera.left = -2;
  tattooMainLight.shadow.camera.right = 2;
  tattooMainLight.shadow.camera.top = 2.5;
  tattooMainLight.shadow.camera.bottom = -2.5;
  tattooMainLight.shadow.bias = -0.001;
  tattooScene.add(tattooMainLight);

  tattooFillLight = new THREE.DirectionalLight(0xfff5ea, 0.3);
  tattooFillLight.position.set(-3, 1, 2);
  tattooScene.add(tattooFillLight);

  tattooRimLight = new THREE.DirectionalLight(0xffffff, 0.25);
  tattooRimLight.position.set(0, 3, -3);
  tattooScene.add(tattooRimLight);

  applyTattooSceneLighting();
  
  // Fabric canvas to Three.js texture
  tattooTexture = new THREE.CanvasTexture(tattooFabricCanvas.getElement());
  tattooTexture.flipY = false;
  tattooTexture.colorSpace = THREE.SRGBColorSpace;
  
  tattooUpperTexture = new THREE.CanvasTexture(tattooFabricCanvas.upperCanvasEl);
  tattooUpperTexture.flipY = false;
  tattooUpperTexture.colorSpace = THREE.SRGBColorSpace;
  
  tattooMaterial = new THREE.MeshStandardMaterial({
    map: tattooTexture,
    roughness: 0.6,
    metalness: 0.1,
    skinning: true,
    transparent: true,
    alphaTest: 0.05,
    polygonOffset: true,
    polygonOffsetFactor: -4,
    polygonOffsetUnits: -4,
    depthWrite: false
  });

  tattooMaterial.onBeforeCompile = (shader) => {
    shader.uniforms.upperMap = { value: tattooUpperTexture };
    
    // Pass our own UV from vertex to fragment to avoid version-specific variable names
    shader.vertexShader = shader.vertexShader.replace(
      '#include <common>',
      `#include <common>
       varying vec2 vUpperUv;`
    );
    shader.vertexShader = shader.vertexShader.replace(
      '#include <begin_vertex>',
      `#include <begin_vertex>
       vUpperUv = uv;`
    );
    
    shader.fragmentShader = shader.fragmentShader.replace(
      '#include <common>',
      `#include <common>
       varying vec2 vUpperUv;
       uniform sampler2D upperMap;`
    );
    
    shader.fragmentShader = shader.fragmentShader.replace(
      '#include <map_fragment>',
      `#include <map_fragment>
       #ifdef USE_MAP
         vec4 upperColor = texture2D(upperMap, vUpperUv);
         diffuseColor.rgb = mix(diffuseColor.rgb, upperColor.rgb, upperColor.a);
         diffuseColor.a = max(diffuseColor.a, upperColor.a);
       #endif
      `
    );
  };
  
  // 3D Projector
  if (!tattooProjectorMesh && THREE.TransformControls) {
    tattooTransformControls = new THREE.TransformControls(tattooCamera, tattooRenderer.domElement);
    tattooTransformControls.addEventListener('dragging-changed', (e) => {
      tattooControls.enabled = !e.value;
    });
    tattooScene.add(tattooTransformControls);
    
    const geo = new THREE.BoxGeometry(1, 1, 1);
    const mat = new THREE.MeshBasicMaterial({ color: 0x00ff00, wireframe: true, transparent: true, opacity: 0.5 });
    tattooProjectorMesh = new THREE.Mesh(geo, mat);
    tattooProjectorMesh.visible = false;
    tattooScene.add(tattooProjectorMesh);
    tattooTransformControls.attach(tattooProjectorMesh);
  }
  
  // Baker Material
  tattooBakerMaterial = new THREE.ShaderMaterial({
    skinning: true,
    uniforms: {
      projectionTexture: { value: null },
      projectorMatrix: { value: new THREE.Matrix4() },
      projectorForward: { value: new THREE.Vector3(0,0,-1) },
      projectionType: { value: 0 }
    },
    vertexShader: `
      #include <common>
      #include <uv_pars_vertex>
      #include <skinning_pars_vertex>

      varying vec4 vProjectorCoords;
      varying float vProjectorDot;
      uniform mat4 projectorMatrix;
      uniform vec3 projectorForward;

      void main() {
        #include <uv_vertex>
        #include <skinbase_vertex>
        #include <beginnormal_vertex>
        #include <skinnormal_vertex>
        #include <defaultnormal_vertex>

        #include <begin_vertex>
        #include <skinning_vertex>

        vProjectorCoords = projectorMatrix * modelMatrix * vec4(transformed, 1.0);
        vec3 normalWorld = normalize(mat3(modelMatrix) * objectNormal);
        vProjectorDot = dot(normalWorld, -projectorForward);
        gl_Position = vec4(uv.x * 2.0 - 1.0, uv.y * 2.0 - 1.0, 0.0, 1.0);
      }
    `,
    fragmentShader: `
      varying vec4 vProjectorCoords;
      varying float vProjectorDot;
      uniform sampler2D projectionTexture;
      uniform int projectionType;
      void main() {
        if (vProjectorCoords.w > 0.0) {
          vec3 localPos = vProjectorCoords.xyz / vProjectorCoords.w;
          
          if (projectionType == 1) {
            // Cylindrical
            float angle = atan(localPos.x, localPos.z);
            float u = angle / (2.0 * 3.14159265) + 0.5;
            float v = localPos.y + 0.5;
            if (localPos.y >= -0.5 && localPos.y <= 0.5 && localPos.x >= -0.5 && localPos.x <= 0.5 && localPos.z >= -0.5 && localPos.z <= 0.5) {
              vec4 col = texture2D(projectionTexture, vec2(u, v));
              gl_FragColor = col;
            } else {
              gl_FragColor = vec4(0.0);
            }
          } else {
            // Planar
            if (vProjectorDot > 0.0) {
              vec3 projCoords = localPos + 0.5;
              if (projCoords.x >= 0.0 && projCoords.x <= 1.0 && 
                  projCoords.y >= 0.0 && projCoords.y <= 1.0 && 
                  projCoords.z >= 0.0 && projCoords.z <= 1.0) {
                  vec4 col = texture2D(projectionTexture, projCoords.xy);
                  col.a *= smoothstep(0.0, 0.15, vProjectorDot);
                  gl_FragColor = col;
              } else {
                  gl_FragColor = vec4(0.0);
              }
            } else {
              gl_FragColor = vec4(0.0);
            }
          }
        } else {
          gl_FragColor = vec4(0.0);
        }
      }
    `,
    transparent: true,
    side: THREE.DoubleSide
  });
  
  loadTattooModel(document.getElementById('tattooGenderSelect').value);
  
  // 3D Painting Raycast Logic
  let isDragging3D = false;
  let lastCanvasPos = null;
  let active3DTool = null;
  let previous3DTool = null;
  let isDraggingProjector = false;

  tattooRenderer.domElement.addEventListener('pointerdown', (e) => {
    if (e.button === 0 && tattooCurrentMode === '3D') {
      // Let TransformControls work if it is currently hovering an axis
      if (tattooTransformControls && tattooTransformControls.axis !== null) return;
      
      if (e.ctrlKey) {
        active3DTool = tattooCurrentTool;
      } else if (e.altKey) {
        active3DTool = 'eraser';
      } else if (e.shiftKey) {
        if (tattooProjectorMesh && tattooProjectorMesh.visible) {
          const wrapper = document.getElementById('tattoo3DWrapper');
          const rect = wrapper.getBoundingClientRect();
          let cx = e.clientX, cy = e.clientY;
          tattooMouse.x = ((cx - rect.left) / rect.width) * 2 - 1;
          tattooMouse.y = -((cy - rect.top) / rect.height) * 2 + 1;
          tattooRaycaster.setFromCamera(tattooMouse, tattooCamera);
          
          // Only raycast against original meshes, not overlay meshes, to get correct bone weights if possible.
          // But overlay meshes are perfectly fine for position and normal.
          const overlayMeshes = [];
          tattooScene.traverse(c => { if(c.isMesh && c.material === tattooMaterial) overlayMeshes.push(c); });
          const intersects = tattooRaycaster.intersectObjects(overlayMeshes, false);
          
          if (intersects.length > 0) {
            snapProjectorToSurface(intersects[0]);
            isDraggingProjector = true;
            tattooControls.enabled = false;
          }
        }
        e.stopPropagation();
        return;
      } else {
        return; // Normal orbit rotation
      }
      
      e.stopPropagation();
      tattooControls.enabled = false;
      isDragging3D = true;
      
      previous3DTool = tattooCurrentTool;
      if (active3DTool !== tattooCurrentTool) {
        setTattooTool(active3DTool);
      }
      
      const uvCoords = getUVFromRaycast(e);
      if (uvCoords) synthesizeFabricEvent('mouse:down', uvCoords.x, uvCoords.y, e);
    }
  }, true);

  window.addEventListener('pointermove', (e) => {
    if (isDraggingProjector && tattooCurrentMode === '3D') {
      e.stopPropagation();
      const wrapper = document.getElementById('tattoo3DWrapper');
      const rect = wrapper.getBoundingClientRect();
      let cx = e.clientX, cy = e.clientY;
      tattooMouse.x = ((cx - rect.left) / rect.width) * 2 - 1;
      tattooMouse.y = -((cy - rect.top) / rect.height) * 2 + 1;
      tattooRaycaster.setFromCamera(tattooMouse, tattooCamera);
      const overlayMeshes = [];
      tattooScene.traverse(c => { if(c.isMesh && c.material === tattooMaterial) overlayMeshes.push(c); });
      const intersects = tattooRaycaster.intersectObjects(overlayMeshes, false);
      if (intersects.length > 0) {
        snapProjectorToSurface(intersects[0]);
      }
    } else if (isDragging3D && tattooCurrentMode === '3D') {
      e.stopPropagation();
      const uvCoords = getUVFromRaycast(e);
      if (uvCoords) {
        if (lastCanvasPos) {
          const dx = uvCoords.x - lastCanvasPos.x;
          const dy = uvCoords.y - lastCanvasPos.y;
          const dist2D = Math.sqrt(dx*dx + dy*dy);
          
          // Check 3D distance to detect jumping to another body part (e.g. torso to arm)
          const dist3D = uvCoords.point3D.distanceTo(lastCanvasPos.point3D);
          
          if (dist2D > 30 || dist3D > 0.05) {
            // Jumped across UV seam or depth discontinuity! End stroke at OLD position.
            synthesizeFabricEvent('mouse:up', lastCanvasPos.x, lastCanvasPos.y, e);
            // Start a new stroke at the NEW position
            synthesizeFabricEvent('mouse:down', uvCoords.x, uvCoords.y, e);
          } else {
            synthesizeFabricEvent('mouse:move', uvCoords.x, uvCoords.y, e);
          }
        } else {
          synthesizeFabricEvent('mouse:move', uvCoords.x, uvCoords.y, e);
        }
        lastCanvasPos = uvCoords;
      }
    }
  }, true);

  window.addEventListener('pointerup', (e) => {
    if (isDraggingProjector) {
      e.stopPropagation();
      isDraggingProjector = false;
      tattooControls.enabled = true;
      return;
    }
    if (isDragging3D) {
      e.stopPropagation();
      isDragging3D = false;
      tattooControls.enabled = true;
      
      if (tattooCurrentMode === '3D') {
        const uvCoords = getUVFromRaycast(e) || lastCanvasPos;
        if (uvCoords) synthesizeFabricEvent('mouse:up', uvCoords.x, uvCoords.y, e);
        
        const activeObj = tattooFabricCanvas.getActiveObject();
        if(activeObj && !activeObj.sourceMode) activeObj.sourceMode = '3D';
      }
      lastCanvasPos = null;
      active3DTool = null;
      if (previous3DTool && previous3DTool !== tattooCurrentTool) {
        setTattooTool(previous3DTool);
      }
      previous3DTool = null;
    }
  }, true);
  
  window.addEventListener('mousemove', (e) => {
    if ((isDragging3D || isDraggingProjector) && tattooCurrentMode === '3D') {
      e.stopPropagation();
    }
  }, true);

  window.addEventListener('mouseup', (e) => {
    if ((isDragging3D || isDraggingProjector) && tattooCurrentMode === '3D') {
      e.stopPropagation();
    }
  }, true);
  
  function getUVFromRaycast(e) {
    const wrapper = document.getElementById('tattoo3DWrapper');
    const rect = wrapper.getBoundingClientRect();
    let cx = e.clientX, cy = e.clientY;
    if (cx < rect.left) cx = rect.left;
    if (cx > rect.right) cx = rect.right;
    if (cy < rect.top) cy = rect.top;
    if (cy > rect.bottom) cy = rect.bottom;
    
    tattooMouse.x = ((cx - rect.left) / rect.width) * 2 - 1;
    tattooMouse.y = -((cy - rect.top) / rect.height) * 2 + 1;
    
    tattooRaycaster.setFromCamera(tattooMouse, tattooCamera);
    const overlayMeshes = [];
    tattooScene.traverse(c => { if(c.isMesh && c.material === tattooMaterial) overlayMeshes.push(c); });
    
    const intersects = tattooRaycaster.intersectObjects(overlayMeshes, false);
    if (intersects.length > 0) {
      const hit = intersects[0];
      if (hit.uv) {
        return { 
          x: hit.uv.x * tattooFabricCanvas.width, 
          y: hit.uv.y * tattooFabricCanvas.height,
          point3D: hit.point,
          normal: hit.face ? hit.face.normal : null
        };
      }
    }
    return null;
  }
  
  function snapProjectorToSurface(hit) {
    if (!tattooProjectorMesh) return;
    
    // Position
    tattooProjectorMesh.position.copy(hit.point);
    
    // Normal
    const normal = hit.face.normal.clone();
    const normalMatrix = new THREE.Matrix3().getNormalMatrix(hit.object.matrixWorld);
    normal.applyMatrix3(normalMatrix).normalize();
    
    // Find closest bone to determine limb axis
    let closestBone = null;
    let minBoneDist = Infinity;
    
    tattooScene.traverse(c => {
      if (c.isBone) {
        const bonePos = new THREE.Vector3().setFromMatrixPosition(c.matrixWorld);
        const dist = bonePos.distanceTo(hit.point);
        if (dist < minBoneDist) {
          minBoneDist = dist;
          closestBone = c;
        }
      }
    });
    
    let upVector = new THREE.Vector3(0, 1, 0);
    if (closestBone) {
      if (closestBone.children.length > 0) {
        const childBone = closestBone.children.find(c => c.isBone) || closestBone.children[0];
        const p1 = new THREE.Vector3().setFromMatrixPosition(closestBone.matrixWorld);
        const p2 = new THREE.Vector3().setFromMatrixPosition(childBone.matrixWorld);
        upVector.subVectors(p2, p1).normalize();
      } else if (closestBone.parent && closestBone.parent.isBone) {
        const p1 = new THREE.Vector3().setFromMatrixPosition(closestBone.parent.matrixWorld);
        const p2 = new THREE.Vector3().setFromMatrixPosition(closestBone.matrixWorld);
        upVector.subVectors(p2, p1).normalize();
      }
      if (upVector.lengthSq() < 0.001) upVector.set(0, 1, 0);
    }
    
    tattooProjectorMesh.up.copy(upVector);
    tattooProjectorMesh.lookAt(hit.point.clone().add(normal));
    
    if (tattooTransformControls) {
      tattooTransformControls.update();
    }
  }

  function synthesizeFabricEvent(eventName, logicalX, logicalY, originalEvent) {
    if (!tattooFabricCanvas || !tattooFabricCanvas.lowerCanvasEl) return;
    const rect = tattooFabricCanvas.lowerCanvasEl.getBoundingClientRect();
    const clientX = rect.left + (logicalX / tattooFabricCanvas.width) * rect.width;
    const clientY = rect.top + (logicalY / tattooFabricCanvas.height) * rect.height;
    
    const evData = { 
      clientX, clientY, 
      type: eventName.replace('mouse:', 'mouse'), 
      preventDefault: () => {}, 
      stopPropagation: () => {},
      shiftKey: originalEvent ? originalEvent.shiftKey : false
    };
    if (eventName === 'mouse:down') tattooFabricCanvas._onMouseDown(evData);
    else if (eventName === 'mouse:move') tattooFabricCanvas._onMouseMove(evData);
    else if (eventName === 'mouse:up') tattooFabricCanvas._onMouseUp(evData);
    
    if (tattooTexture) tattooTexture.needsUpdate = true;
    if (tattooUpperTexture) tattooUpperTexture.needsUpdate = true;
  }
  
  window.addEventListener('resize', () => {
    if (document.getElementById('tattooStudioModal').style.display !== 'none') {
      tattooCamera.aspect = wrapper.clientWidth / wrapper.clientHeight;
      tattooCamera.updateProjectionMatrix();
      tattooRenderer.setSize(wrapper.clientWidth, wrapper.clientHeight);
      // 2D canvas scaling is handled by updateCanvasScale
    }
  });
  
  function animate() {
    requestAnimationFrame(animate);
    if (document.getElementById('tattooStudioModal').style.display !== 'none') {
      tattooControls.update();
      
      // Update projector matrix for shader
      if (tattooProjectorMesh && tattooProjectorMesh.visible) {
        const pMat = new THREE.Matrix4().copy(tattooProjectorMesh.matrixWorld).invert();
        const pFwd = new THREE.Vector3(0, 0, -1).transformDirection(tattooProjectorMesh.matrixWorld).normalize();
        tattooScene.traverse(child => {
          if (child.isMesh && child.userData.shader) {
            child.userData.shader.uniforms.projectorMatrix.value.copy(pMat);
            child.userData.shader.uniforms.projectionTexture.value = tattooProjectionTexture;
            child.userData.shader.uniforms.projectionType.value = tattooProjectionType;
            if (child.userData.shader.uniforms.projectorForward) {
              child.userData.shader.uniforms.projectorForward.value.copy(pFwd);
            }
          }
        });
      }
      
      tattooRenderer.render(tattooScene, tattooCamera);
    }
  }
  animate();

  setupTattoo3DControls();
}

const TATTOO_LIGHTING_MODES = {
  standard: {
    ambient: 1.15, ambientColor: 0xffffff,
    main: 0.75, mainColor: 0xfffaed,
    fill: 0.3, fillColor: 0xfff5ea,
    rim: 0.25, rimColor: 0xffffff
  },
  studio: {
    ambient: 1.25, ambientColor: 0xffffff,
    main: 0.85, mainColor: 0xffffff,
    fill: 0.4, fillColor: 0xebf2ff,
    rim: 0.4, rimColor: 0xffffff
  },
  natural: {
    ambient: 1.3, ambientColor: 0xffffff,
    main: 0.6, mainColor: 0xffffff,
    fill: 0.25, fillColor: 0xffffff,
    rim: 0.15, rimColor: 0xffffff
  },
  warm: {
    ambient: 1.0, ambientColor: 0xfff8ee,
    main: 0.85, mainColor: 0xffd1a4,
    fill: 0.35, fillColor: 0xffe4cc,
    rim: 0.35, rimColor: 0xffd1a4
  },
  contrast: {
    ambient: 0.6, ambientColor: 0xffffff,
    main: 1.15, mainColor: 0xffffff,
    fill: 0.15, fillColor: 0xffffff,
    rim: 0.5, rimColor: 0xffffff
  }
};

let tattooCurrentLightingMode = 'standard';

function applyTattooSceneLighting() {
  if (!tattooAmbientLight || !tattooMainLight || !tattooFillLight || !tattooRimLight) return;
  const selectEl = document.getElementById('tattooLightSelect');
  if (selectEl && selectEl.value) {
    tattooCurrentLightingMode = selectEl.value;
  }
  const cfg = TATTOO_LIGHTING_MODES[tattooCurrentLightingMode] || TATTOO_LIGHTING_MODES.standard;
  const factor = Math.max(0, 1.0 + (tattooLightingLevel / 100.0));

  tattooAmbientLight.intensity = cfg.ambient * factor;
  tattooAmbientLight.color.setHex(cfg.ambientColor);
  tattooMainLight.intensity = cfg.main * factor;
  tattooMainLight.color.setHex(cfg.mainColor);
  tattooFillLight.intensity = cfg.fill * factor;
  tattooFillLight.color.setHex(cfg.fillColor);
  tattooRimLight.intensity = cfg.rim * factor;
  tattooRimLight.color.setHex(cfg.rimColor);
}

function setTattooLightingMode(mode) {
  tattooCurrentLightingMode = mode;
  applyTattooSceneLighting();
}

function rotateTattooModel(angleRad) {
  if (tattooMesh) tattooMesh.rotation.y += angleRad;
}

function rotateTattooModelX(angleRad) {
  if (tattooMesh) tattooMesh.rotation.x += angleRad;
}

function zoomTattooCamera(factor) {
  if (!tattooCamera || !tattooControls) return;
  const dir = tattooCamera.position.clone().sub(tattooControls.target);
  dir.multiplyScalar(factor);
  tattooCamera.position.copy(tattooControls.target).add(dir);
  tattooControls.update();
}

function resetTattooCameraAndModel() {
  if (tattooMesh) tattooMesh.rotation.set(0, 0, 0);
  if (tattooCamera && tattooControls) {
    tattooCamera.position.set(0, 1.2, 2.6);
    tattooControls.target.set(0, 1.2, 0);
    tattooControls.update();
  }
}

function takeTattooScreenshot() {
  if (!tattooRenderer || !tattooScene || !tattooCamera) return;
  tattooRenderer.render(tattooScene, tattooCamera);
  const dataUrl = tattooRenderer.domElement.toDataURL('image/png');
  const link = document.createElement('a');
  link.download = 'tattoo_3d_screenshot.png';
  link.href = dataUrl;
  link.click();
}

function takeTattooPreviewScreenshot() {
  if (!tattooRenderer || !tattooScene || !tattooCamera) return;

  const prevCanvas = document.createElement('canvas');
  prevCanvas.width = 104;
  prevCanvas.height = 148;
  const prevRenderer = new THREE.WebGLRenderer({
    canvas: prevCanvas,
    antialias: true,
    alpha: true,
    preserveDrawingBuffer: true
  });
  prevRenderer.setSize(104, 148, false);
  prevRenderer.setPixelRatio(1);
  prevRenderer.shadowMap.enabled = tattooUseGlobalShadows;
  prevRenderer.shadowMap.type = THREE.PCFSoftShadowMap;
  prevRenderer.toneMapping = THREE.ACESFilmicToneMapping;
  prevRenderer.toneMappingExposure = 1.05;

  const prevCamera = tattooCamera.clone();
  prevCamera.aspect = 104 / 148;
  prevCamera.updateProjectionMatrix();

  prevRenderer.render(tattooScene, prevCamera);
  const dataUrl = prevCanvas.toDataURL('image/png');

  const link = document.createElement('a');
  link.download = 'tattoo_preview_104x148.png';
  link.href = dataUrl;
  link.click();

  prevRenderer.dispose();
}

function setupTattoo3DControls() {
  const wrapper = document.getElementById('tattoo3DWrapper');

  // 1. Lighting dropdown
  const tattooLightSelect = document.getElementById('tattooLightSelect');
  if (tattooLightSelect) {
    tattooLightSelect.addEventListener('change', () => {
      setTattooLightingMode(tattooLightSelect.value);
    });
  }

  // 2. 3D Settings Popover
  const btnTattoo3dSettings = document.getElementById('btnTattoo3dSettings');
  const popoverTattoo3dSettings = document.getElementById('popoverTattoo3dSettings');
  if (btnTattoo3dSettings && popoverTattoo3dSettings) {
    btnTattoo3dSettings.addEventListener('click', (e) => {
      e.stopPropagation();
      popoverTattoo3dSettings.hidden = !popoverTattoo3dSettings.hidden;
    });
    popoverTattoo3dSettings.addEventListener('click', (e) => {
      e.stopPropagation();
    });
  }

  // Background toggle & color palette
  const btnTattooBgToggle = document.getElementById('btnTattooBgToggle');
  if (btnTattooBgToggle) {
    btnTattooBgToggle.addEventListener('click', () => {
      try { localStorage.removeItem('tattoo_3d_custom_bg'); } catch(e) {}
      tattooBgIndex = (tattooBgIndex + 1) % tattooBgStyles.length;
      try { localStorage.setItem('tattoo_3d_bg_index', tattooBgIndex); } catch(e) {}
      updateTattooBgColorDisplay(tattooBgStyles[tattooBgIndex]);
    });
  }

  const btnTattooBgColorSquare = document.getElementById('btnTattooBgColorSquare');
  const tattooBgColorPicker = document.getElementById('tattooBgColorPicker');
  if (btnTattooBgColorSquare && tattooBgColorPicker) {
    btnTattooBgColorSquare.addEventListener('click', (e) => {
      e.stopPropagation();
      tattooBgColorPicker.click();
    });
    const onTattooCustomColor = (e) => {
      const hex = e.target.value;
      try { localStorage.setItem('tattoo_3d_custom_bg', hex); } catch(e) {}
      updateTattooBgColorDisplay(hex);
    };
    tattooBgColorPicker.addEventListener('input', onTattooCustomColor);
    tattooBgColorPicker.addEventListener('change', onTattooCustomColor);
  }

  // 3D Scene Lighting Slider
  const tattooLightIntensitySlider = document.getElementById('tattooLightIntensitySlider');
  const tattooLightIntensityValue = document.getElementById('tattooLightIntensityValue');
  if (tattooLightIntensitySlider) {
    tattooLightIntensitySlider.value = tattooLightingLevel;
    if (tattooLightIntensityValue) {
      tattooLightIntensityValue.textContent = (tattooLightingLevel > 0 ? '+' : '') + tattooLightingLevel + '%';
    }
    tattooLightIntensitySlider.addEventListener('input', (e) => {
      tattooLightingLevel = parseInt(e.target.value, 10) || 0;
      if (tattooLightIntensityValue) {
        tattooLightIntensityValue.textContent = (tattooLightingLevel > 0 ? '+' : '') + tattooLightingLevel + '%';
      }
      applyTattooSceneLighting();
      try {
        localStorage.setItem('tattoo_3d_lighting_level', tattooLightingLevel);
      } catch(err) {}
    });
    tattooLightIntensitySlider.addEventListener('click', (e) => e.stopPropagation());
  }

  // Screenshots
  const btnTattooScreenshot = document.getElementById('btnTattooScreenshot');
  if (btnTattooScreenshot) {
    btnTattooScreenshot.addEventListener('click', () => {
      takeTattooScreenshot();
      if (popoverTattoo3dSettings) popoverTattoo3dSettings.hidden = true;
    });
  }

  const btnTattooPreviewScreenshot = document.getElementById('btnTattooPreviewScreenshot');
  if (btnTattooPreviewScreenshot) {
    btnTattooPreviewScreenshot.addEventListener('click', () => {
      takeTattooPreviewScreenshot();
      if (popoverTattoo3dSettings) popoverTattoo3dSettings.hidden = true;
    });
  }

  // 3. Left Toolbar - Camera Menu & Presets
  const btnTattooCameraMenu = document.getElementById('btnTattooCameraMenu');
  const popoverTattooCameraMenu = document.getElementById('popoverTattooCameraMenu');
  if (btnTattooCameraMenu && popoverTattooCameraMenu) {
    btnTattooCameraMenu.addEventListener('click', (e) => {
      e.stopPropagation();
      popoverTattooCameraMenu.hidden = !popoverTattooCameraMenu.hidden;
    });
    popoverTattooCameraMenu.addEventListener('click', (e) => {
      if (e.target.tagName === 'BUTTON' || e.target.closest('button')) {
        popoverTattooCameraMenu.hidden = true;
      } else {
        e.stopPropagation();
      }
    });
  }

  // Camera presets
  const setCamPreset = (posY, posZ, tgtY) => {
    if (!tattooCamera || !tattooControls) return;
    tattooCamera.position.set(0, posY, posZ);
    tattooControls.target.set(0, tgtY !== undefined ? tgtY : posY, 0);
    tattooControls.update();
  };

  const pBody = document.getElementById('tattooCamPresetBody');
  if (pBody) pBody.addEventListener('click', () => setCamPreset(1.0, 2.4, 1.0));

  const pBack = document.getElementById('tattooCamPresetBack');
  if (pBack) pBack.addEventListener('click', () => setCamPreset(1.0, -2.4, 1.0));

  const pUpper = document.getElementById('tattooCamPresetUpper');
  if (pUpper) pUpper.addEventListener('click', () => setCamPreset(1.25, 1.3, 1.25));

  const pLower = document.getElementById('tattooCamPresetLower');
  if (pLower) pLower.addEventListener('click', () => setCamPreset(0.55, 1.4, 0.55));

  const pHead = document.getElementById('tattooCamPresetHead');
  if (pHead) pHead.addEventListener('click', () => setCamPreset(1.6, 0.7, 1.6));

  const pFeet = document.getElementById('tattooCamPresetFeet');
  if (pFeet) pFeet.addEventListener('click', () => setCamPreset(0.15, 0.8, 0.15));

  const pTop = document.getElementById('tattooCamPresetTop');
  if (pTop) pTop.addEventListener('click', () => setCamPreset(2.7, 0.05, 1.0));

  // 4. Model 90-degree Rotations
  const btnRotUp = document.getElementById('btnTattooRotateUp90');
  if (btnRotUp) btnRotUp.addEventListener('click', () => rotateTattooModelX(-Math.PI / 2));

  const btnRotDown = document.getElementById('btnTattooRotateDown90');
  if (btnRotDown) btnRotDown.addEventListener('click', () => rotateTattooModelX(Math.PI / 2));

  const btnRotLeft = document.getElementById('btnTattooRotateLeft90');
  if (btnRotLeft) btnRotLeft.addEventListener('click', () => rotateTattooModel(-Math.PI / 2));

  const btnRotRight = document.getElementById('btnTattooRotateRight90');
  if (btnRotRight) btnRotRight.addEventListener('click', () => rotateTattooModel(Math.PI / 2));

  // 5. Zoom Buttons
  const btnZoomIn = document.getElementById('btnTattooZoomIn25');
  if (btnZoomIn) btnZoomIn.addEventListener('click', () => zoomTattooCamera(0.75));

  const btnZoomOut = document.getElementById('btnTattooZoomOut25');
  if (btnZoomOut) btnZoomOut.addEventListener('click', () => zoomTattooCamera(1.25));

  // 6. Reset Camera & Model Rotation
  const btnReset = document.getElementById('btnTattooTransformReset');
  if (btnReset) btnReset.addEventListener('click', () => resetTattooCameraAndModel());

  // 7. Poses Menu Popover
  const btnTattooTogglePoses = document.getElementById('btnTattooTogglePoses');
  const popoverTattooPoses = document.getElementById('popoverTattooPoses');
  if (btnTattooTogglePoses && popoverTattooPoses) {
    btnTattooTogglePoses.addEventListener('click', (e) => {
      e.stopPropagation();
      const isHidden = popoverTattooPoses.hidden;
      // Close other popovers
      if (popoverTattoo3dSettings) popoverTattoo3dSettings.hidden = true;
      if (popoverTattooCameraMenu) popoverTattooCameraMenu.hidden = true;

      if (isHidden) {
        popoverTattooPoses.hidden = false;
        loadTattooPosesList();
      } else {
        popoverTattooPoses.hidden = true;
      }
    });
  }

  // Close popovers on click outside
  document.addEventListener('click', (e) => {
    if (popoverTattoo3dSettings && !popoverTattoo3dSettings.hidden) {
      if (!popoverTattoo3dSettings.contains(e.target) && e.target !== btnTattoo3dSettings && !btnTattoo3dSettings.contains(e.target)) {
        popoverTattoo3dSettings.hidden = true;
      }
    }
    if (popoverTattooCameraMenu && !popoverTattooCameraMenu.hidden) {
      if (!popoverTattooCameraMenu.contains(e.target) && e.target !== btnTattooCameraMenu && !btnTattooCameraMenu.contains(e.target)) {
        popoverTattooCameraMenu.hidden = true;
      }
    }
    if (popoverTattooPoses && !popoverTattooPoses.hidden) {
      if (!popoverTattooPoses.contains(e.target) && e.target !== btnTattooTogglePoses && !btnTattooTogglePoses.contains(e.target)) {
        popoverTattooPoses.hidden = true;
      }
    }
  });
}

function loadTattooPosesList() {
  const popover = document.getElementById('popoverTattooPoses');
  if (!popover) return;
  popover.innerHTML = `<div style="padding: 10px; color: var(--text-dim); text-align: center; font-size: 11px;">${window.t ? window.t('tattoo.poses_loading') : 'Загрузка...'}</div>`;

  fetch('/api/poses/list')
    .then(res => res.json())
    .then(poses => {
      if (poses && Array.isArray(poses)) {
        poses.sort((a, b) => {
          const nameA = (a.name || '').toLowerCase();
          const nameB = (b.name || '').toLowerCase();
          return nameA.localeCompare(nameB, undefined, { numeric: true, sensitivity: 'base' });
        });
      }
      popover.innerHTML = '';
      
      // Reset button (T-pose)
      const resetBtn = document.createElement('button');
      resetBtn.className = 'popover-item';
      resetBtn.style.textAlign = 'left';
      resetBtn.style.borderBottom = '1px solid var(--border-glass)';
      resetBtn.innerHTML = `<span style="color: var(--accent-cyan);">${window.t ? window.t('tattoo.poses_reset') : '🧍 Сбросить позу (T-pose)'}</span>`;
      if (!tattooCurrentPoseUrl) resetBtn.classList.add('active');
      resetBtn.onclick = () => {
        popover.querySelectorAll('.popover-item').forEach(i => i.classList.remove('active'));
        resetBtn.classList.add('active');
        tattooCurrentPoseUrl = null;
        resetTattooMannequinPose();
      };
      popover.appendChild(resetBtn);

      if (!poses || poses.length === 0) {
        const emptyDiv = document.createElement('div');
        emptyDiv.style.cssText = 'padding: 10px; color: var(--text-dim); text-align: center; font-size: 11px;';
        emptyDiv.textContent = window.t ? window.t('tattoo.poses_empty') : 'Нет поз в папке public/rig/poses/';
        popover.appendChild(emptyDiv);
        return;
      }

      poses.forEach(pose => {
        const btn = document.createElement('button');
        btn.className = 'popover-item';
        btn.style.textAlign = 'left';
        btn.innerHTML = `<span>🕺 ${pose.name}</span>`;
        btn.title = pose.name;
        if (tattooCurrentPoseUrl === pose.url) {
          btn.classList.add('active');
        }

        btn.onclick = () => {
          popover.querySelectorAll('.popover-item').forEach(i => i.classList.remove('active'));
          btn.classList.add('active');
          tattooCurrentPoseUrl = pose.url;
          applyTattooPoseUrl(pose.url);
        };
        popover.appendChild(btn);
      });
    })
    .catch(err => {
      console.error('Failed to load poses in tattoo studio:', err);
      popover.innerHTML = `<div style="padding: 10px; color: #ff6b6b; text-align: center; font-size: 11px;">${window.t ? window.t('tattoo.poses_error') : 'Ошибка загрузки списка поз'}</div>`;
    });
}

function resetTattooMannequinPose() {
  if (!tattooMesh) return;
  tattooMesh.traverse(child => {
    if (child.isBone && child.userData.bindPosition) {
      child.position.copy(child.userData.bindPosition);
      child.quaternion.copy(child.userData.bindQuaternion);
      child.scale.copy(child.userData.bindScale);
      child.updateMatrix();
    }
  });
  tattooMesh.updateMatrixWorld(true);
  tattooMesh.traverse(child => {
    if (child.isSkinnedMesh && child.skeleton) {
      child.skeleton.update();
    }
  });
}

function applyTattooPoseUrl(url) {
  if (!url || !tattooMesh) return;
  if (url.toLowerCase().endsWith('.glb')) {
    const loader = new THREE.GLTFLoader();
    loader.load(url, (gltf) => {
      applyTattooPoseFromGLTF(gltf);
    }, undefined, (e) => {
      console.error('Failed to load pose GLB in tattoo studio:', e);
    });
  } else if (url.toLowerCase().endsWith('.json')) {
    fetch(url)
      .then(r => r.json())
      .then(data => applyTattooPoseFromJSON(data))
      .catch(e => {
        console.error('Failed to load pose JSON in tattoo studio:', e);
      });
  }
}

function applyTattooPoseFromGLTF(gltf) {
  if (!tattooMesh) return;
  let appliedCount = 0;
  if (gltf.animations && gltf.animations.length > 0) {
    const clip = gltf.animations[0];
    clip.tracks.forEach(track => {
      const parts = track.name.split('.');
      const nodeName = parts[0];
      const prop = parts[1];
      const bone = tattooMesh.getObjectByName(nodeName);
      if (bone && track.values.length > 0) {
        if (prop === 'quaternion') {
          bone.quaternion.fromArray(track.values);
          appliedCount++;
        } else if (prop === 'position') {
          bone.position.fromArray(track.values);
          appliedCount++;
        } else if (prop === 'scale') {
          bone.scale.fromArray(track.values);
          appliedCount++;
        }
        bone.updateMatrix();
      }
    });
  } else {
    const poseBones = {};
    gltf.scene.traverse(child => {
      poseBones[child.name] = child;
    });
    tattooMesh.traverse(child => {
      if (child.isBone && poseBones[child.name]) {
        const src = poseBones[child.name];
        child.position.copy(src.position);
        child.quaternion.copy(src.quaternion);
        child.scale.copy(src.scale);
        child.updateMatrix();
        appliedCount++;
      }
    });
  }
  tattooMesh.updateMatrixWorld(true);
  tattooMesh.traverse(child => {
    if (child.isSkinnedMesh && child.skeleton) {
      child.skeleton.update();
    }
  });
  console.log(`Tattoo Studio: Pose applied to ${appliedCount} bones.`);
}

function applyTattooPoseFromJSON(poseData) {
  if (!tattooMesh || !poseData) return;
  const bones = poseData.bones || poseData;
  let appliedCount = 0;
  tattooMesh.traverse(child => {
    if (child.isBone && bones[child.name]) {
      const bd = bones[child.name];
      if (bd.quaternion) {
        child.quaternion.fromArray(bd.quaternion);
        appliedCount++;
      } else if (bd.rotation) {
        child.rotation.fromArray(bd.rotation);
        appliedCount++;
      }
      if (bd.position) {
        child.position.fromArray(bd.position);
        appliedCount++;
      }
      if (bd.scale) {
        child.scale.fromArray(bd.scale);
        appliedCount++;
      }
      child.updateMatrix();
    }
  });
  tattooMesh.updateMatrixWorld(true);
  tattooMesh.traverse(child => {
    if (child.isSkinnedMesh && child.skeleton) {
      child.skeleton.update();
    }
  });
  console.log(`Tattoo Studio: JSON Pose applied to ${appliedCount} bones.`);
}

function updateBrushStyle() {
  if (!tattooFabricCanvas || !tattooFabricCanvas.freeDrawingBrush) return;
  const isEraser = document.getElementById('btnToolEraser').classList.contains('active');

  let size, opacity, hardness, hexColor;
  if (isEraser) {
    size = parseInt(document.getElementById('tattooEraserSize').value, 10);
    opacity = parseInt(document.getElementById('tattooEraserOpacity').value, 10) / 100;
    hardness = parseInt(document.getElementById('tattooEraserHardness').value, 10) / 100;
    hexColor = '#ffffff'; // Eraser is always white
  } else {
    size = parseInt(document.getElementById('tattooBrushSize').value, 10);
    opacity = parseInt(document.getElementById('tattooBrushOpacity').value, 10) / 100;
    hardness = parseInt(document.getElementById('tattooBrushHardness').value, 10) / 100;
    hexColor = document.getElementById('tattooBrushColor').value;
    
    if (tattooCurrentTool === 'dodge') {
      hexColor = '#ffffff';
    } else if (tattooCurrentTool === 'burn') {
      hexColor = '#000000';
    }
  }

  tattooFabricCanvas.freeDrawingBrush.width = size;

  const r = parseInt(hexColor.slice(1, 3), 16) || 0;
  const g = parseInt(hexColor.slice(3, 5), 16) || 0;
  const b = parseInt(hexColor.slice(5, 7), 16) || 0;

  if (hardness >= 1) {
    tattooFabricCanvas.freeDrawingBrush.color = `rgba(${r}, ${g}, ${b}, ${opacity})`;
    tattooFabricCanvas.freeDrawingBrush.shadow = null;
  } else {
    const mainAlpha = opacity * Math.max(0.01, hardness);
    tattooFabricCanvas.freeDrawingBrush.color = `rgba(${r}, ${g}, ${b}, ${mainAlpha})`;
    
    const blurAmount = (size / 2) * (1 - hardness) * 1.5;
    const shadowAlpha = opacity * (1 - hardness);
    
    tattooFabricCanvas.freeDrawingBrush.shadow = new fabric.Shadow({
      blur: blurAmount,
      offsetX: 0,
      offsetY: 0,
      affectStroke: true,
      color: `rgba(${r}, ${g}, ${b}, ${shadowAlpha})`
    });
  }
}

window.setTattooBrushColor = function(hex) {
  const cInput = document.getElementById('tattooBrushColor');
  const hInput = document.getElementById('tattooBrushColorHex');
  if (cInput) cInput.value = hex;
  if (hInput) hInput.value = hex;
  updateBrushStyle();
}

window.activateTattooEyedropper = function() {
  if (window.EyeDropper) {
    const eyeDropper = new EyeDropper();
    eyeDropper.open().then(result => {
      setTattooBrushColor(result.sRGBHex);
    }).catch(e => {
      // User canceled or error, do nothing
    });
  } else {
    // Fallback: open the native color picker dialog
    const colorInput = document.getElementById('tattooBrushColor');
    if (colorInput) colorInput.click();
  }
}

function setTattooTool(tool) {
  if (tool === 'eyedropper') {
    activateTattooEyedropper();
    // Re-apply the current tool state to keep the user in their active drawing mode
    return setTattooTool(tattooCurrentTool || 'brush');
  }

  tattooCurrentTool = tool;
  tattooShiftAnchor = null;
  const btns = document.querySelectorAll('.tool-btn-tattoo');
  btns.forEach(b => b.classList.remove('active'));
  document.getElementById('tattooBrushSettings').style.display = 'none';
  document.getElementById('tattooEraserSettings').style.display = 'none';
  document.getElementById('tattooTextSettings').style.display = 'none';
  tattooFabricCanvas.isDrawingMode = false;
  tattooFabricCanvas.defaultCursor = 'default';
  
  if (tool === 'select') {
    document.getElementById('btnToolSelect').classList.add('active');
  } else if (tool === 'pan') {
    document.getElementById('btnToolPan').classList.add('active');
    tattooFabricCanvas.defaultCursor = 'grab';
  } else if (tool === 'brush') {
    document.getElementById('btnToolBrush').classList.add('active');
    document.getElementById('tattooBrushSettings').style.display = 'block';
    tattooFabricCanvas.isDrawingMode = true;
    tattooFabricCanvas.freeDrawingBrush = new fabric.PencilBrush(tattooFabricCanvas);
    updateBrushStyle();
  } else if (tool === 'eraser') {
    document.getElementById('btnToolEraser').classList.add('active');
    document.getElementById('tattooEraserSettings').style.display = 'block';
    tattooFabricCanvas.isDrawingMode = true;
    tattooFabricCanvas.freeDrawingBrush = new fabric.PencilBrush(tattooFabricCanvas);
    updateBrushStyle();
  } else if (tool === 'spray') {
    document.getElementById('btnToolSpray').classList.add('active');
    document.getElementById('tattooBrushSettings').style.display = 'block';
    tattooFabricCanvas.isDrawingMode = true;
    tattooFabricCanvas.freeDrawingBrush = new fabric.SprayBrush(tattooFabricCanvas);
    updateBrushStyle();
  } else if (tool === 'dodge') {
    document.getElementById('btnToolDodge').classList.add('active');
    document.getElementById('tattooBrushSettings').style.display = 'block';
    tattooFabricCanvas.isDrawingMode = true;
    tattooFabricCanvas.freeDrawingBrush = new fabric.PencilBrush(tattooFabricCanvas);
    updateBrushStyle();
  } else if (tool === 'burn') {
    document.getElementById('btnToolBurn').classList.add('active');
    document.getElementById('tattooBrushSettings').style.display = 'block';
    tattooFabricCanvas.isDrawingMode = true;
    tattooFabricCanvas.freeDrawingBrush = new fabric.PencilBrush(tattooFabricCanvas);
    updateBrushStyle();
  } else if (tool === 'text') {
    document.getElementById('btnToolText').classList.add('active');
    document.getElementById('tattooTextSettings').style.display = 'block';
    const font = document.getElementById('tattooFontSelect').value;
    const isVert = document.getElementById('btnTextVert').classList.contains('active');
    
    const defaultText = window.t ? window.t('tattoo.default_text') : 'Текст';
    const textObj = new fabric.IText(defaultText, {
      left: tattooBaseWidth / 2,
      top: tattooBaseHeight / 2,
      fontFamily: font,
      fill: '#000000',
      fontSize: 40,
      charSpacing: isVert ? -100 : 0
    });
    if(isVert) {
      textObj.text = textObj.text.split('').join('\n');
    }
    textObj.sourceMode = tattooCurrentMode;
    tattooFabricCanvas.add(textObj);
    tattooFabricCanvas.setActiveObject(textObj);
  } else if (tool === 'rect') {
    document.getElementById('btnToolRect').classList.add('active');
    const rect = new fabric.Rect({
      left: tattooBaseWidth / 2,
      top: tattooBaseHeight / 2,
      fill: 'rgba(0,0,0,1)',
      width: 100,
      height: 100
    });
    rect.sourceMode = tattooCurrentMode;
    tattooFabricCanvas.add(rect);
    tattooFabricCanvas.setActiveObject(rect);
  } else if (tool === 'circle') {
    document.getElementById('btnToolCircle').classList.add('active');
    const circle = new fabric.Circle({
      left: tattooBaseWidth / 2,
      top: tattooBaseHeight / 2,
      fill: 'rgba(0,0,0,1)',
      radius: 50
    });
    circle.sourceMode = tattooCurrentMode;
    tattooFabricCanvas.add(circle);
    tattooFabricCanvas.setActiveObject(circle);
  }
  
  if (window.handleTattooSelection) {
    window.handleTattooSelection();
  }
}

function setTattooTextOrientation(dir) {
  document.getElementById('btnTextHoriz').classList.toggle('active', dir === 'horizontal');
  document.getElementById('btnTextVert').classList.toggle('active', dir === 'vertical');
  
  const activeObj = tattooFabricCanvas.getActiveObject();
  if (activeObj && activeObj.type === 'i-text') {
    const isVert = (dir === 'vertical');
    // Basic vertical text transformation
    const cleanText = activeObj.text.replace(/\n/g, '');
    activeObj.text = isVert ? cleanText.split('').join('\n') : cleanText;
    tattooFabricCanvas.renderAll();
    saveTattooHistory(window.t ? window.t('tattoo.hist_mod_text') : 'Изменен текст');
  }
}

window.updateTattooTextProperty = function(property, value) {
  if (!tattooFabricCanvas) return;
  const activeObj = tattooFabricCanvas.getActiveObject();
  if (activeObj && activeObj.type === 'i-text') {
    activeObj.set(property, value);
    tattooFabricCanvas.renderAll();
    saveTattooHistory(window.t ? window.t('tattoo.hist_mod_text') : 'Изменен текст');
  }
}

window.toggleTattooTextProperty = function(property, valueOn, valueOff) {
  if (!tattooFabricCanvas) return;
  const activeObj = tattooFabricCanvas.getActiveObject();
  if (activeObj && activeObj.type === 'i-text') {
    const isCurrentlyOn = activeObj.get(property) === valueOn;
    activeObj.set(property, isCurrentlyOn ? valueOff : valueOn);
    tattooFabricCanvas.renderAll();
    
    // Update button background visual state
    const btnMap = {
      'fontWeight': 'tattooTextBold',
      'fontStyle': 'tattooTextItalic'
    };
    if (btnMap[property]) {
      const btn = document.getElementById(btnMap[property]);
      if (btn) {
        btn.style.background = !isCurrentlyOn ? 'rgba(255,255,255,0.2)' : 'transparent';
      }
    }
    
    saveTattooHistory(window.t ? window.t('tattoo.hist_mod_text') : 'Изменен текст');
  }
}

function addTattooImageLayer() {
  document.getElementById('tattooImageInput').click();
}

onTattooDomReady(() => {
  const input = document.getElementById('tattooImageInput');
  if(input) {
    input.addEventListener('change', (e) => {
      const file = e.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = (f) => {
        if (tattooCurrentMode === '3D') {
          // Add as 3D Projection
          const tex = new THREE.TextureLoader().load(f.target.result);
          tex.colorSpace = THREE.SRGBColorSpace;
          tattooProjectionTexture = tex;
          
          tattooProjectorMesh.position.set(0, 1.2, 0.5); // In front of torso
          tattooProjectorMesh.scale.set(0.3, 0.3, 0.5); // Default size
          tattooProjectorMesh.rotation.set(0, 0, 0);
          
          tattooProjectorMesh.visible = true;
          tattooTransformControls.visible = true;
          tattooTransformControls.enabled = true;
          
          document.getElementById('tattooBakeSection').style.display = 'block';
        } else {
          // Add as standard 2D layer
          fabric.Image.fromURL(f.target.result, (img) => {
            img.scaleToWidth(200);
            img.set({ left: tattooBaseWidth/2 - 100, top: tattooBaseHeight/2 });
            img.sourceMode = tattooCurrentMode;
            tattooFabricCanvas.add(img);
            tattooFabricCanvas.setActiveObject(img);
            if(tattooTexture) tattooTexture.needsUpdate = true;
          });
        }
      };
      reader.readAsDataURL(file);
      e.target.value = '';
    });
  }
  
  const exportBtn = document.getElementById('btnTattooExportBtm');
  if(exportBtn) {
    exportBtn.addEventListener('click', () => {
      exportTattooPackage();
    });
  }
  
  const pngBtn = document.getElementById('btnTattooExportPNG');
  if(pngBtn) {
    pngBtn.addEventListener('click', () => {
      const oldBg = tattooFabricCanvas.backgroundImage;
      tattooFabricCanvas.setBackgroundImage(null, () => {
        const dataURL = tattooFabricCanvas.toDataURL({ format: 'png', multiplier: 1 });
        tattooFabricCanvas.setBackgroundImage(oldBg, tattooFabricCanvas.renderAll.bind(tattooFabricCanvas));
        
        const a = document.createElement('a');
        a.href = dataURL;
        a.download = 'tattoo_texture.png';
        a.click();
      });
    });
  }
  
  // Font select logic is handled by inline onchange calling updateTattooTextProperty

  // Track layer settings
  const tattooObjOpacityElem = document.getElementById('tattooObjOpacity');
  if (tattooObjOpacityElem) {
      tattooObjOpacityElem.addEventListener('input', (e) => {
        if (tattooFabricCanvas) {
          const obj = tattooFabricCanvas.getActiveObject();
          if (obj) {
            obj.set('opacity', parseInt(e.target.value, 10)/100);
            tattooFabricCanvas.renderAll();
            if(tattooTexture) tattooTexture.needsUpdate = true;
          }
        }
      });
  }
});

function bakeTattooProjection() {
  if (!tattooProjectorMesh || !tattooProjectorMesh.visible || !tattooMesh) return;
  
  const rt = new THREE.WebGLRenderTarget(tattooBaseWidth, tattooBaseHeight, {
    format: THREE.RGBAFormat,
    type: THREE.UnsignedByteType,
    colorSpace: THREE.SRGBColorSpace
  });
  
  const bakeCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  
  const originalMaterials = new Map();
  tattooMesh.traverse((child) => {
    if (child.isMesh && child.material) {
      originalMaterials.set(child, child.material);
      if (child.material === tattooMaterial) {
        child.visible = false;
      } else {
        child.material = tattooBakerMaterial;
        tattooBakerMaterial.uniforms.projectorMatrix.value.copy(new THREE.Matrix4().copy(tattooProjectorMesh.matrixWorld).invert());
        tattooBakerMaterial.uniforms.projectionTexture.value = tattooProjectionTexture;
        tattooBakerMaterial.uniforms.projectionType.value = tattooProjectionType;
        const pFwd = new THREE.Vector3(0, 0, -1).transformDirection(tattooProjectorMesh.matrixWorld).normalize();
        tattooBakerMaterial.uniforms.projectorForward.value.copy(pFwd);
      }
    }
  });
  
  const oldTarget = tattooRenderer.getRenderTarget();
  const oldClearColor = new THREE.Color();
  const oldClearAlpha = tattooRenderer.getClearAlpha();
  tattooRenderer.getClearColor(oldClearColor);
  
  tattooMesh.updateMatrixWorld(true);
  tattooMesh.traverse((child) => {
    if (child.isSkinnedMesh && child.skeleton) {
      child.skeleton.update();
    }
  });

  tattooRenderer.setRenderTarget(rt);
  tattooRenderer.setClearColor(0x000000, 0);
  tattooRenderer.clear();
  tattooRenderer.render(tattooMesh, bakeCamera);
  
  const buffer = new Uint8Array(tattooBaseWidth * tattooBaseHeight * 4);
  tattooRenderer.readRenderTargetPixels(rt, 0, 0, tattooBaseWidth, tattooBaseHeight, buffer);
  
  tattooRenderer.setRenderTarget(oldTarget);
  tattooRenderer.setClearColor(oldClearColor, oldClearAlpha);
  rt.dispose();
  
  tattooMesh.traverse((child) => {
    if (child.isMesh) {
      if (originalMaterials.has(child)) {
        child.material = originalMaterials.get(child);
      }
      child.visible = true;
    }
  });
  
  tattooProjectorMesh.visible = false;
  tattooTransformControls.visible = false;
  tattooTransformControls.enabled = false;
  document.getElementById('tattooBakeSection').style.display = 'none';
  
  // Clear the projection from the shader so it doesn't double-render!
  tattooProjectionTexture = null;
  tattooMesh.traverse((child) => {
    if (child.isMesh && child.userData.shader) {
      child.userData.shader.uniforms.projectionTexture.value = null;
    }
  });
  
  const canvas = document.createElement('canvas');
  canvas.width = tattooBaseWidth;
  canvas.height = tattooBaseHeight;
  const ctx = canvas.getContext('2d');
  const imgData = ctx.createImageData(tattooBaseWidth, tattooBaseHeight);
  
  // Canvas ImageData is top-down, but WebGL buffer is aligned so row 0 is uv.y=0
  for (let y = 0; y < tattooBaseHeight; y++) {
    for (let x = 0; x < tattooBaseWidth; x++) {
      const srcIdx = (y * tattooBaseWidth + x) * 4;
      const dstIdx = (y * tattooBaseWidth + x) * 4;
      imgData.data[dstIdx] = buffer[srcIdx];
      imgData.data[dstIdx+1] = buffer[srcIdx+1];
      imgData.data[dstIdx+2] = buffer[srcIdx+2];
      imgData.data[dstIdx+3] = buffer[srcIdx+3];
    }
  }
  
  ctx.putImageData(imgData, 0, 0);
  const dataUrl = canvas.toDataURL('image/png');
  
  fabric.Image.fromURL(dataUrl, (img) => {
    img.set({ left: 0, top: 0, selectable: false, evented: false });
    img.sourceMode = '3D-Baked';
    tattooFabricCanvas.add(img);
    tattooFabricCanvas.setActiveObject(img);
    if (tattooTexture) tattooTexture.needsUpdate = true;
    saveTattooHistory('Запечена 3D Проекция');
  });
}

// --- New UI Features ---
window.toggleTattooMode = function() {
  if (tattooCurrentMode === '2D') {
    setTattooMode('3D');
  } else {
    setTattooMode('2D');
  }
};
window.updateUVOpacity = function(val) {
  const bgDiv = document.getElementById('tattooBgDiv');
  if (bgDiv) {
    bgDiv.style.opacity = (val / 100).toString();
  }
};

window.setTattooCameraView = function(view) {
  if (!tattooCamera || !tattooControls) return;
  const dist = 1.5; 
  const target = tattooControls.target;
  switch (view) {
    case 'front': tattooCamera.position.set(target.x, target.y, target.z + dist); break;
    case 'back': tattooCamera.position.set(target.x, target.y, target.z - dist); break;
    case 'left': tattooCamera.position.set(target.x + dist, target.y, target.z); break;
    case 'right': tattooCamera.position.set(target.x - dist, target.y, target.z); break;
    case 'top': tattooCamera.position.set(target.x, target.y + dist, target.z); break;
    case 'bottom': tattooCamera.position.set(target.x, target.y - dist, target.z); break;
  }
  tattooCamera.lookAt(target);
  tattooControls.update();
};

onTattooDomReady(() => {
  const resizer = document.getElementById('tattooResizer');
  const canvasWrapper = document.getElementById('tattooCanvasWrapper');
  let isResizingWorkspace = false;
  
  if (resizer && canvasWrapper) {
    resizer.addEventListener('mousedown', (e) => {
      isResizingWorkspace = true;
      document.body.style.cursor = 'col-resize';
      e.preventDefault();
    });
    
    window.addEventListener('mousemove', (e) => {
      if (!isResizingWorkspace) return;
      const workspace = document.getElementById('tattooWorkspace');
      const rect = workspace.getBoundingClientRect();
      let newWidth = ((e.clientX - rect.left - 250) / (rect.width - 500)) * 100; 
      if (newWidth < 10) newWidth = 10;
      if (newWidth > 90) newWidth = 90;
      canvasWrapper.style.width = newWidth + '%';
      window.dispatchEvent(new Event('resize'));
    });
    
    window.addEventListener('mouseup', () => {
      if (isResizingWorkspace) {
        isResizingWorkspace = false;
        document.body.style.cursor = '';
        window.dispatchEvent(new Event('resize'));
      }
    });
  }

  // Right sidebar vertical resizer logic
  const rightResizer = document.getElementById('tattooRightResizer');
  const layersSection = document.getElementById('tattooLayersSection');
  const historySection = document.getElementById('tattooHistorySection');
  let isResizingRight = false;
  
  if (rightResizer && layersSection && historySection) {
    // Load saved ratio
    const savedRatio = localStorage.getItem('tattooRightSidebarRatio');
    if (savedRatio) {
      layersSection.style.flex = savedRatio + ' 1 0%';
      historySection.style.height = 'auto';
      historySection.style.flex = (100 - parseFloat(savedRatio)) + ' 1 0%';
    }
    
    rightResizer.addEventListener('mousedown', (e) => {
      isResizingRight = true;
      document.body.style.cursor = 'row-resize';
      e.preventDefault();
    });
    
    window.addEventListener('mousemove', (e) => {
      if (!isResizingRight) return;
      const container = layersSection.parentElement;
      const rect = container.getBoundingClientRect();
      const actionsPanel = container.lastElementChild;
      const actionsHeight = actionsPanel.getBoundingClientRect().height;
      const headerOffset = 0; // if container has padding, otherwise top is exact
      
      const availableHeight = rect.height - actionsHeight - rightResizer.offsetHeight;
      let newHeightY = e.clientY - rect.top;
      let ratio = (newHeightY / availableHeight) * 100;
      
      if (ratio < 10) ratio = 10;
      if (ratio > 90) ratio = 90;
      
      layersSection.style.flex = ratio + ' 1 0%';
      historySection.style.height = 'auto';
      historySection.style.flex = (100 - ratio) + ' 1 0%';
      
      localStorage.setItem('tattooRightSidebarRatio', ratio);
    });
    
    window.addEventListener('mouseup', () => {
      if (isResizingRight) {
        isResizingRight = false;
        document.body.style.cursor = '';
      }
    });
  }
});

// --- Project Save/Load ---
window.exportTattooProject = async function() {
  if (!tattooFabricCanvas) return;
  const projectData = {
    version: 1,
    baseWidth: tattooBaseWidth,
    baseHeight: tattooBaseHeight,
    canvasData: tattooFabricCanvas.toJSON(['sourceMode', 'selectable', 'id', 'opacity'])
  };
  const jsonStr = JSON.stringify(projectData, null, 2);
  let savedPath = null;
  let fileName = "tattoo_project.json";

  if (window.electronAPI && typeof window.electronAPI.saveFile === 'function') {
    try {
      savedPath = await window.electronAPI.saveFile({
        title: window.t ? window.t('tattoo.save_project_dialog_title', {}, 'Сохранить проект татуировки') : 'Сохранить проект татуировки',
        defaultPath: fileName,
        filters: [
          { name: 'Tattoo Project (*.json)', extensions: ['json'] },
          { name: 'All Files (*.*)', extensions: ['*'] }
        ]
      });
      if (!savedPath) {
        return; // User canceled
      }
      fileName = savedPath.split(/[\/\\]/).pop();
    } catch (e) {
      console.warn('[Tattoo] electronAPI.saveFile failed, falling back to download:', e);
    }
  }

  const dataStr = "data:text/json;charset=utf-8," + encodeURIComponent(jsonStr);
  const a = document.createElement('a');
  a.href = dataStr;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);

  // Log to Action History
  try {
    const layerCount = (tattooFabricCanvas.getObjects ? tattooFabricCanvas.getObjects().length : 0);
    const bodyTypeSelect = document.getElementById('tattooBodyType');
    const bodyTypeName = (bodyTypeSelect && bodyTypeSelect.selectedOptions && bodyTypeSelect.selectedOptions[0])
      ? bodyTypeSelect.selectedOptions[0].textContent.trim()
      : '';
    fetch('/api/history/log', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        action_type: 'tattoo_project_save',
        category: 'tattoo',
        title: window.t ? window.t('history.action_tattoo_project_save', {}, 'Сохранение проекта татуировки (.json)') : 'Сохранение проекта татуировки (.json)',
        target_name: fileName,
        target_path: savedPath || fileName,
        target_full_path: savedPath || '',
        details: {
          file_name: fileName,
          layers_count: layerCount,
          resolution: `${tattooBaseWidth}x${tattooBaseHeight}`,
          body_type_name: bodyTypeName,
          approx_size: `${(jsonStr.length / 1024).toFixed(1)} KB`
        }
      })
    }).catch(() => {});
  } catch (e) {
    console.warn('[Tattoo] Failed to log project export to history:', e);
  }
};

window.importTattooProject = function(event) {
  const file = event.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = function(e) {
    try {
      const projectData = JSON.parse(e.target.result);
      if (projectData.baseWidth && projectData.baseHeight && projectData.canvasData) {
        initTattooCanvas(projectData.baseWidth, projectData.baseHeight);
        isTattooHistoryAction = true;
        tattooFabricCanvas.loadFromJSON(projectData.canvasData, () => {
          tattooFabricCanvas.renderAll();
          isTattooHistoryAction = false;
          tattooHistory = [];
          tattooActionDescriptions = [];
          tattooHistoryIndex = -1;
          saveTattooHistory(window.t ? window.t('tattoo.hist_load_proj') : 'Загрузка проекта');
          renderLayersUI();
        });
      } else {
        alert(window.t ? window.t('tattoo.err_proj_format') : "Неверный формат файла проекта.");
      }
    } catch(err) {
      alert(window.t ? window.t('tattoo.err_proj_read') : "Ошибка чтения файла проекта.");
      console.error(err);
    }
  };
  reader.readAsText(file);
  event.target.value = ''; // Reset input
};

// --- Sidebar Resizers ---
onTattooDomReady(() => {
  const leftSidebar = document.getElementById('tattooLeftSidebar');
  const leftResizer = document.getElementById('tattooLeftSidebarResizer');
  const rightSidebar = document.getElementById('tattooRightSidebar');
  const rightResizer = document.getElementById('tattooRightSidebarResizer');

  const savedLeftWidth = localStorage.getItem('tattooLeftSidebarWidth');
  if (savedLeftWidth && leftSidebar) {
    const parsed = parseInt(savedLeftWidth, 10);
    if (!isNaN(parsed) && parsed >= 150) leftSidebar.style.width = parsed + 'px';
  }

  const savedRightWidth = localStorage.getItem('tattooRightSidebarWidth');
  if (savedRightWidth && rightSidebar) {
    const parsed = parseInt(savedRightWidth, 10);
    if (!isNaN(parsed) && parsed >= 150) rightSidebar.style.width = parsed + 'px';
  }

  let isResizingLeftSidebar = false;
  let isResizingRightSidebar = false;

  if (leftResizer) {
    leftResizer.addEventListener('mousedown', (e) => {
      isResizingLeftSidebar = true;
      document.body.style.cursor = 'col-resize';
      e.preventDefault();
    });
  }

  if (rightResizer) {
    rightResizer.addEventListener('mousedown', (e) => {
      isResizingRightSidebar = true;
      document.body.style.cursor = 'col-resize';
      e.preventDefault();
    });
  }

  window.addEventListener('mousemove', (e) => {
    if (isResizingLeftSidebar) {
      let newWidth = e.clientX;
      if (newWidth < 150) newWidth = 150;
      if (newWidth > 400) newWidth = 400;
      leftSidebar.style.width = newWidth + 'px';
      localStorage.setItem('tattooLeftSidebarWidth', newWidth);
      window.dispatchEvent(new Event('resize'));
    }
    if (isResizingRightSidebar) {
      let newWidth = window.innerWidth - e.clientX;
      if (newWidth < 150) newWidth = 150;
      if (newWidth > 400) newWidth = 400;
      rightSidebar.style.width = newWidth + 'px';
      localStorage.setItem('tattooRightSidebarWidth', newWidth);
      window.dispatchEvent(new Event('resize'));
    }
  });

  window.addEventListener('mouseup', () => {
    if (isResizingLeftSidebar || isResizingRightSidebar) {
      isResizingLeftSidebar = false;
      isResizingRightSidebar = false;
      document.body.style.cursor = '';
      window.dispatchEvent(new Event('resize'));
    }
  });
});

// Global Hotkeys for Tattoo Studio
document.addEventListener('keydown', (e) => {
  if (!document.getElementById('tattooStudioModal') || document.getElementById('tattooStudioModal').style.display === 'none') return;
  if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;

  // Tools hotkeys
  if (!e.ctrlKey && !e.altKey && !e.metaKey) {
    if (e.key.toLowerCase() === 'b') {
      setTattooTool('brush');
    } else if (e.key.toLowerCase() === 'e') {
      setTattooTool('eraser');
    } else if (e.key.toLowerCase() === 't') {
      setTattooTool('text');
    } else if (e.key.toLowerCase() === 'i') {
      activateTattooEyedropper();
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      deleteSelectedTattooLayer();
    }
  }

  // Ctrl combos
  if (e.ctrlKey || e.metaKey) {
    if (e.key.toLowerCase() === 'z') {
      e.preventDefault();
      if (e.shiftKey) {
        tattooRedo();
      } else {
        tattooUndo();
      }
    } else if (e.key.toLowerCase() === 's') {
      e.preventDefault();
      const exportBtn = document.getElementById('btnTattooExportPNG');
      if(exportBtn) exportBtn.click();
    }
  }
});

// Shift straight line (Click-to-Click & Drag) & Ctrl panning overrides for PencilBrush & BaseBrush
let tattooShiftAnchor = null;
let isShiftDrawingLine = false;
let shiftLineStart = null;

function createTattooStraightLine(p1, p2) {
  if (!tattooFabricCanvas) return null;
  const brush = tattooFabricCanvas.freeDrawingBrush;
  const isEraser = tattooCurrentTool === 'eraser';
  
  const strokeColor = brush ? (brush.color || '#000000') : '#000000';
  const strokeWidth = brush ? (brush.width || 10) : 10;
  const strokeShadow = brush ? brush.shadow : null;

  // Build SVG path
  const pathData = `M ${p1.x} ${p1.y} L ${p2.x} ${p2.y}`;
  const pathObj = new fabric.Path(pathData, {
    fill: null,
    stroke: strokeColor,
    strokeWidth: strokeWidth,
    strokeLineCap: 'round',
    strokeLineJoin: 'round',
    shadow: strokeShadow ? new fabric.Shadow(strokeShadow) : null,
    selectable: false,
    evented: false
  });

  if (isEraser) {
    pathObj.set('globalCompositeOperation', 'destination-out');
  } else if (tattooCurrentTool === 'dodge') {
    pathObj.set('globalCompositeOperation', 'color-dodge');
  } else if (tattooCurrentTool === 'burn') {
    pathObj.set('globalCompositeOperation', 'color-burn');
    pathObj.set('stroke', '#000000');
  }

  tattooFabricCanvas.add(pathObj);
  tattooFabricCanvas.fire('path:created', { path: pathObj });
  tattooFabricCanvas.renderAll();
  if (tattooUpperTexture) tattooUpperTexture.needsUpdate = true;
  if (tattooTexture) tattooTexture.needsUpdate = true;

  return pathObj;
}

const origPencilMouseDown = fabric.PencilBrush.prototype.onMouseDown;
fabric.PencilBrush.prototype.onMouseDown = function(pointer, options) {
  if (window.isPanning2D || (options && options.e && (options.e.ctrlKey || options.e.metaKey || options.e.button === 1 || window.tattooCurrentTool === 'pan'))) {
    if (this._reset) this._reset();
    return;
  }

  const isShift = !!(options && options.e && options.e.shiftKey);
  const clickPt = new fabric.Point(pointer.x, pointer.y);

  if (isShift) {
    if (tattooShiftAnchor) {
      // Connect previous anchor A to current clickPt B
      isShiftDrawingLine = true;
      shiftLineStart = new fabric.Point(tattooShiftAnchor.x, tattooShiftAnchor.y);
      window.tattooStrokeStartPoint = { x: shiftLineStart.x, y: shiftLineStart.y };

      this._points = [shiftLineStart, clickPt];
      if (this.canvas) this.canvas.clearContext(this.canvas.contextTop);
      this._render();
      return;
    } else {
      // First click with Shift -> Set start anchor A and place dot
      tattooShiftAnchor = clickPt;
      shiftLineStart = clickPt;
      isShiftDrawingLine = true;
      window.tattooStrokeStartPoint = { x: clickPt.x, y: clickPt.y };
      createTattooStraightLine(clickPt, new fabric.Point(clickPt.x + 0.01, clickPt.y + 0.01));
      if (this.canvas) this.canvas.clearContext(this.canvas.contextTop);
      return;
    }
  }

  // Normal freehand drawing
  isShiftDrawingLine = false;
  shiftLineStart = null;
  tattooShiftAnchor = clickPt;
  window.tattooStrokeStartPoint = { x: clickPt.x, y: clickPt.y };
  origPencilMouseDown.call(this, pointer, options);
};

const origPencilMouseMove = fabric.PencilBrush.prototype.onMouseMove;
fabric.PencilBrush.prototype.onMouseMove = function(pointer, options) {
  if (window.isPanning2D || (options && options.e && (options.e.ctrlKey || options.e.metaKey || options.e.button === 1 || window.tattooCurrentTool === 'pan'))) {
    return;
  }

  const isShift = !!(options && options.e && options.e.shiftKey);
  if (isShift && isShiftDrawingLine && shiftLineStart) {
    const endPt = new fabric.Point(pointer.x, pointer.y);
    this._points = [shiftLineStart, endPt];
    if (this.canvas) this.canvas.clearContext(this.canvas.contextTop);
    this._render();
    return;
  }

  if (!isShiftDrawingLine) {
    origPencilMouseMove.call(this, pointer, options);

    // Real-time mirror rendering
    const isEraser = window.tattooCurrentTool === 'eraser';
    const mirrorH = document.getElementById(isEraser ? 'tattooEraserMirrorH' : 'tattooBrushMirrorH')?.checked;
    const mirrorV = document.getElementById(isEraser ? 'tattooEraserMirrorV' : 'tattooBrushMirrorV')?.checked;

    if (mirrorH || mirrorV) {
      if (this.canvas) this.canvas.clearContext(this.canvas.contextTop);
      this._render();
    }
  }
};

const origPencilMouseUp = fabric.PencilBrush.prototype.onMouseUp;
fabric.PencilBrush.prototype.onMouseUp = function(options) {
  if (window.isPanning2D || (options && options.e && (options.e.ctrlKey || options.e.metaKey || options.e.button === 1 || window.tattooCurrentTool === 'pan'))) {
    if (this._reset) this._reset();
    if (this.canvas) this.canvas.clearContext(this.canvas.contextTop);
    isShiftDrawingLine = false;
    shiftLineStart = null;
    return;
  }

  if (isShiftDrawingLine && shiftLineStart) {
    const endPt = (this._points && this._points[1]) ? this._points[1] : shiftLineStart;

    if (this.canvas) this.canvas.clearContext(this.canvas.contextTop);
    if (this._reset) this._reset();

    // Create permanent straight line!
    createTattooStraightLine(shiftLineStart, endPt);

    // Update anchor for next Shift-click in sequence
    tattooShiftAnchor = new fabric.Point(endPt.x, endPt.y);
    isShiftDrawingLine = false;
    shiftLineStart = null;
    return;
  }

  // Normal freehand mouse up
  origPencilMouseUp.call(this, options);

  if (this._points && this._points.length > 0) {
    const last = this._points[this._points.length - 1];
    tattooShiftAnchor = new fabric.Point(last.x, last.y);
  }
  isShiftDrawingLine = false;
  shiftLineStart = null;
};

if (fabric.BaseBrush && fabric.BaseBrush.prototype) {
  const origBaseMouseDown = fabric.BaseBrush.prototype.onMouseDown;
  fabric.BaseBrush.prototype.onMouseDown = function(pointer, options) {
    if (window.isPanning2D || (options && options.e && (options.e.ctrlKey || options.e.metaKey || options.e.button === 1 || window.tattooCurrentTool === 'pan'))) {
      if (this._reset) this._reset();
      return;
    }
    if (origBaseMouseDown && this.constructor !== fabric.PencilBrush) {
      origBaseMouseDown.call(this, pointer, options);
    }
  };
  const origBaseMouseMove = fabric.BaseBrush.prototype.onMouseMove;
  fabric.BaseBrush.prototype.onMouseMove = function(pointer, options) {
    if (window.isPanning2D || (options && options.e && (options.e.ctrlKey || options.e.metaKey || options.e.button === 1 || window.tattooCurrentTool === 'pan'))) {
      return;
    }
    if (origBaseMouseMove && this.constructor !== fabric.PencilBrush) {
      origBaseMouseMove.call(this, pointer, options);
    }
  };
  const origBaseMouseUp = fabric.BaseBrush.prototype.onMouseUp;
  fabric.BaseBrush.prototype.onMouseUp = function(options) {
    if (window.isPanning2D || (options && options.e && (options.e.ctrlKey || options.e.metaKey || options.e.button === 1 || window.tattooCurrentTool === 'pan'))) {
      if (this._reset) this._reset();
      if (this.canvas) this.canvas.clearContext(this.canvas.contextTop);
      return;
    }
    if (origBaseMouseUp && this.constructor !== fabric.PencilBrush) {
      origBaseMouseUp.call(this, options);
    }
  };
}
// Text Properties Functions
window.updateTattooTextProperty = function(property, value) {
  const activeObj = tattooFabricCanvas.getActiveObject();
  if (activeObj && activeObj.type === 'i-text') {
    activeObj.set(property, value);
    tattooFabricCanvas.renderAll();
    saveTattooHistory(window.t ? window.t('tattoo.hist_text_prop') : 'Изменено свойство текста');
  }
};
window.toggleTattooTextProperty = function(property, valueOn, valueOff) {
  const activeObj = tattooFabricCanvas.getActiveObject();
  if (activeObj && activeObj.type === 'i-text') {
    const currentValue = activeObj.get(property);
    activeObj.set(property, currentValue === valueOn ? valueOff : valueOn);
    tattooFabricCanvas.renderAll();
    saveTattooHistory(window.t ? window.t('tattoo.hist_text_font') : 'Изменен шрифт текста');
  }
};
window.loadCustomTattooFont = function(event) {
  const file = event.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = function(e) {
    const fontName = 'CustomFont_' + Date.now();
    const fontFace = new FontFace(fontName, e.target.result);
    fontFace.load().then(function(loadedFace) {
      document.fonts.add(loadedFace);
      
      const select = document.getElementById('tattooFontSelect');
      const option = document.createElement('option');
      option.value = fontName;
      option.text = file.name.split('.')[0];
      select.appendChild(option);
      select.value = fontName;
      
      window.updateTattooTextProperty('fontFamily', fontName);
    }).catch(function(error) {
      console.error('Ошибка экспорта:', error);
      alert(window.t ? window.t('tattoo.err_export_failed') : 'Не удалось экспортировать.');
    });
  };
  reader.readAsArrayBuffer(file);
};
const origPencilRender = fabric.PencilBrush.prototype._render;
fabric.PencilBrush.prototype._render = function() {
  const ctx = arguments[0] || (this.canvas && this.canvas.contextTop);
  if (!ctx || !this._points || this._points.length === 0) return;

  if (this._points.length === 2) {
    const p1 = this._points[0], p2 = this._points[1];
    ctx.save();
    ctx.lineCap = this.strokeLineCap || 'round';
    ctx.lineJoin = this.strokeLineJoin || 'round';
    ctx.lineWidth = this.width || 1;
    ctx.strokeStyle = this.color || '#000000';
    ctx.beginPath();
    ctx.moveTo(p1.x, p1.y);
    ctx.lineTo(p2.x, p2.y);
    ctx.stroke();
    ctx.restore();
  } else {
    origPencilRender.apply(this, arguments);
  }

  try {
    const isEraser = window.tattooCurrentTool === 'eraser';
    const mirrorH = document.getElementById(isEraser ? 'tattooEraserMirrorH' : 'tattooBrushMirrorH')?.checked;
    const mirrorV = document.getElementById(isEraser ? 'tattooEraserMirrorV' : 'tattooBrushMirrorV')?.checked;

    if (!mirrorH && !mirrorV) return;
    if (!window.tattooStrokeStartPoint) return;

    const axisX = window.tattooStrokeStartPoint.x;
    const axisY = window.tattooStrokeStartPoint.y;

    const drawMirrorSegment = () => {
      if (this._points.length === 2) {
        ctx.save();
        ctx.lineCap = this.strokeLineCap || 'round';
        ctx.lineJoin = this.strokeLineJoin || 'round';
        ctx.lineWidth = this.width || 1;
        ctx.strokeStyle = this.color || '#000000';
        ctx.beginPath();
        ctx.moveTo(this._points[0].x, this._points[0].y);
        ctx.lineTo(this._points[1].x, this._points[1].y);
        ctx.stroke();
        ctx.restore();
      } else {
        origPencilRender.apply(this, arguments);
      }
    };

    if (mirrorH && !mirrorV) {
      ctx.save();
      ctx.translate(2 * axisX, 0);
      ctx.scale(-1, 1);
      drawMirrorSegment();
      ctx.restore();
    }
    if (mirrorV && !mirrorH) {
      ctx.save();
      ctx.translate(0, 2 * axisY);
      ctx.scale(1, -1);
      drawMirrorSegment();
      ctx.restore();
    }
    if (mirrorH && mirrorV) {
      ctx.save();
      ctx.translate(2 * axisX, 0);
      ctx.scale(-1, 1);
      drawMirrorSegment();
      ctx.restore();

      ctx.save();
      ctx.translate(0, 2 * axisY);
      ctx.scale(1, -1);
      drawMirrorSegment();
      ctx.restore();

      ctx.save();
      ctx.translate(2 * axisX, 2 * axisY);
      ctx.scale(-1, -1);
      drawMirrorSegment();
      ctx.restore();
    }
  } catch(e) {
    console.error('Mirror render error:', e);
  }
};

// --- Fetch system fonts on load ---
onTattooDomReady(async () => {
    if (window.electronAPI && window.electronAPI.getSystemFonts) {
        try {
            const fonts = await window.electronAPI.getSystemFonts();
            if (fonts && fonts.length > 0) {
                const select = document.getElementById('tattooFontSelect');
                if (select) {
                    const currentVal = select.value;
                    select.innerHTML = '';
                    fonts.forEach(font => {
                        const opt = document.createElement('option');
                        opt.value = font;
                        opt.textContent = font;
                        select.appendChild(opt);
                    });
                    if (fonts.includes(currentVal)) {
                        select.value = currentVal;
                    }
                }
            }
        } catch(e) {
            console.error('Failed to load system fonts:', e);
        }
    }
});


window.showTattooAlert = function(message, isError = false, title = null) {
  const modal = document.getElementById('tattooSuccessModal');
  const msgEl = document.getElementById('tattooSuccessModalMessage');
  const titleEl = document.getElementById('tattooSuccessModalTitle');
  const iconEl = document.getElementById('tattooSuccessModalIcon');
  const okBtn = document.getElementById('btnTattooSuccessOk');
  
  if (modal && msgEl) {
    msgEl.textContent = message;
    if (titleEl) {
      const errTitle = (window.t ? window.t('tattoo.alert_title_err', {}, 'Ошибка') : 'Ошибка');
      const okTitle = (window.t ? window.t('tattoo.alert_title_ok', {}, 'Успешно!') : 'Успешно!');
      titleEl.textContent = title || (isError ? errTitle : okTitle);
    }
    if (iconEl) {
      if (isError) {
        iconEl.textContent = '✕';
        iconEl.style.background = 'rgba(239, 68, 68, 0.15)';
        iconEl.style.borderColor = '#ef4444';
        iconEl.style.color = '#ef4444';
      } else {
        iconEl.textContent = '✓';
        iconEl.style.background = 'rgba(0, 255, 153, 0.15)';
        iconEl.style.borderColor = 'var(--accent-plumbob)';
        iconEl.style.color = 'var(--accent-plumbob)';
      }
    }
    if (okBtn) {
      const errBtn = (window.t ? window.t('tattoo.alert_btn_err', {}, 'Понятно') : 'Понятно');
      const okBtnText = (window.t ? window.t('tattoo.alert_btn_ok', {}, 'Отлично') : 'Отлично');
      okBtn.textContent = isError ? errBtn : okBtnText;
    }
    modal.style.display = 'flex';
  } else {
    alert(message);
  }
};

let currentTattooDataURL = null;


async function exportTattooPackage() {
  try {
    if (!tattooFabricCanvas) {
        showTattooAlert(window.t ? window.t('tattoo.err_canvas_not_init') : 'Холст не инициализирован!', true);
        return;
    }
    
    let oldBg = null;
    if (tattooFabricCanvas.backgroundImage) {
        oldBg = tattooFabricCanvas.backgroundImage;
        tattooFabricCanvas.setBackgroundImage(null, tattooFabricCanvas.renderAll.bind(tattooFabricCanvas));
    }
    
    currentTattooDataURL = tattooFabricCanvas.toDataURL({
      format: 'png',
      multiplier: 1
    });
    
    if (oldBg) {
        tattooFabricCanvas.setBackgroundImage(oldBg, tattooFabricCanvas.renderAll.bind(tattooFabricCanvas));
    }
    
    const modal = document.getElementById('tattooPackageModal');
    if (modal) {
        // Automatically select gender based on the mannequin on which the user drew
        const genderSelect = document.getElementById('tattooGenderSelect');
        const activeGender = genderSelect ? genderSelect.value : 'Female';
        const isMale = (activeGender === 'Male' || activeGender === 'male');
        const cbMale = document.getElementById('cbGenderMale');
        const cbFemale = document.getElementById('cbGenderFemale');
        if (cbMale) cbMale.checked = isMale;
        if (cbFemale) cbFemale.checked = !isMale;
        if (typeof window.updateTattooThumbnailVisibility === 'function') {
          window.updateTattooThumbnailVisibility();
        }

        modal.style.display = 'block';
    } else {
        showTattooAlert(window.t ? window.t('tattoo.err_modal_not_found') : 'Модальное окно не найдено в HTML!', true);
    }
  } catch(e) {
    showTattooAlert((window.t ? window.t('tattoo.err_export_prefix') : 'Ошибка при экспорте: ') + e.message, true);
  }
}

window.clearTattooThumbnail = function(gender) {
  if (gender === 'male') {
    const input = document.getElementById('tattooMaleThumbnail');
    if (input) input.value = '';
    const box = document.getElementById('maleThumbnailPreviewBox');
    if (box) box.style.display = 'none';
    const img = document.getElementById('maleThumbnailPreviewImg');
    if (img) img.src = '';
  } else if (gender === 'female') {
    const input = document.getElementById('tattooFemaleThumbnail');
    if (input) input.value = '';
    const box = document.getElementById('femaleThumbnailPreviewBox');
    if (box) box.style.display = 'none';
    const img = document.getElementById('femaleThumbnailPreviewImg');
    if (img) img.src = '';
  }
};

onTattooDomReady(() => {
  const authorInput = document.getElementById('tattooAuthorInput');
  const savedAuthor = localStorage.getItem('tattooAuthorName');
  if (authorInput && savedAuthor) {
      authorInput.value = savedAuthor;
  }

  const cbMale = document.getElementById('cbGenderMale');
  const cbFemale = document.getElementById('cbGenderFemale');
  const maleThumbContainer = document.getElementById('maleThumbnailContainer');
  const femaleThumbContainer = document.getElementById('femaleThumbnailContainer');

  function updateThumbnailVisibility() {
    if (cbMale && maleThumbContainer) {
      maleThumbContainer.style.display = cbMale.checked ? 'block' : 'none';
      if (!cbMale.checked) {
        window.clearTattooThumbnail('male');
      }
    }
    if (cbFemale && femaleThumbContainer) {
      femaleThumbContainer.style.display = cbFemale.checked ? 'block' : 'none';
      if (!cbFemale.checked) {
        window.clearTattooThumbnail('female');
      }
    }
  }
  window.updateTattooThumbnailVisibility = updateThumbnailVisibility;

  if (cbMale) cbMale.addEventListener('change', updateThumbnailVisibility);
  if (cbFemale) cbFemale.addEventListener('change', updateThumbnailVisibility);
  // init
  updateThumbnailVisibility();

  // Setup live image preview when user selects thumbnail files
  const maleThumbInput = document.getElementById('tattooMaleThumbnail');
  const femaleThumbInput = document.getElementById('tattooFemaleThumbnail');
  const malePreviewBox = document.getElementById('maleThumbnailPreviewBox');
  const malePreviewImg = document.getElementById('maleThumbnailPreviewImg');
  const femalePreviewBox = document.getElementById('femaleThumbnailPreviewBox');
  const femalePreviewImg = document.getElementById('femaleThumbnailPreviewImg');

  function bindThumbPreview(inputEl, boxEl, imgEl) {
    if (!inputEl) return;
    inputEl.addEventListener('change', () => {
      if (inputEl.files && inputEl.files[0]) {
        const file = inputEl.files[0];
        const reader = new FileReader();
        reader.onload = (e) => {
          if (imgEl) imgEl.src = e.target.result;
          if (boxEl) boxEl.style.display = 'block';
        };
        reader.readAsDataURL(file);
      } else {
        if (imgEl) imgEl.src = '';
        if (boxEl) boxEl.style.display = 'none';
      }
    });
  }

  bindThumbPreview(maleThumbInput, malePreviewBox, malePreviewImg);
  bindThumbPreview(femaleThumbInput, femalePreviewBox, femalePreviewImg);

  const swatchPicker = document.getElementById('tattooSwatchColorPicker');
  const swatchHex = document.getElementById('tattooSwatchColorHex');
  const swatchPresets = document.querySelectorAll('#tattooSwatchPresets .swatch-quick-btn');

  function updateSwatchColor(hex) {
    if (!hex) return;
    if (!hex.startsWith('#')) hex = '#' + hex;
    if (swatchPicker) swatchPicker.value = hex;
    if (swatchHex) swatchHex.value = hex.toUpperCase();
  }

  if (swatchPicker) {
    swatchPicker.addEventListener('input', (e) => {
      if (swatchHex) swatchHex.value = e.target.value.toUpperCase();
    });
  }

  if (swatchHex) {
    swatchHex.addEventListener('input', (e) => {
      let val = e.target.value.trim();
      if (!val.startsWith('#')) val = '#' + val;
      if (/^#[0-9A-Fa-f]{6}$/.test(val)) {
        if (swatchPicker) swatchPicker.value = val;
      }
    });
  }

  swatchPresets.forEach(btn => {
    btn.addEventListener('click', () => {
      const col = btn.getAttribute('data-color');
      if (col) updateSwatchColor(col);
    });
  });

  const bodyTypeSelect = document.getElementById('tattooBodyTypeSelect');
  const compMethodSelect = document.getElementById('tattooCompMethodSelect');
  if (bodyTypeSelect && compMethodSelect) {
    bodyTypeSelect.addEventListener('change', () => {
      const val = parseInt(bodyTypeSelect.value, 10);
      if ([38, 39, 40, 41, 43, 44, 55, 56, 57, 58, 72, 89, 95, 96, 97, 99, 100].includes(val)) {
        compMethodSelect.value = '3'; // Skin Details / Overlays
      } else if ([29, 31, 33, 34].includes(val)) {
        compMethodSelect.value = '0'; // Makeup / Facepaint / Lipstick
      } else if ([30, 32].includes(val)) {
        compMethodSelect.value = '2'; // Blush / Eyeshadow
      } else {
        compMethodSelect.value = '1'; // Standard for Tattoos, Scars, Body Hair, Nails
      }
    });
  }

  const btnConfirm = document.getElementById('btnConfirmTattooPackage');
  if (btnConfirm) {
    btnConfirm.addEventListener('click', async () => {
      const modal = document.getElementById('tattooPackageModal');
      
      let ages_flags = 0;
      if (document.getElementById('cbAgeToddler')?.checked) ages_flags |= 2;
      if (document.getElementById('cbAgeChild')?.checked) ages_flags |= 4;
      if (document.getElementById('cbAgeTeen')?.checked) ages_flags |= 8;
      if (document.getElementById('cbAgeYA')?.checked) ages_flags |= 16;
      if (document.getElementById('cbAgeAdult')?.checked) ages_flags |= 32;
      if (document.getElementById('cbAgeElder')?.checked) ages_flags |= 64;
      
      let gender_flags = 0;
      if (document.getElementById('cbGenderMale')?.checked) gender_flags |= 4096;
      if (document.getElementById('cbGenderFemale')?.checked) gender_flags |= 8192;
      
      const bodyTypeSelect = document.getElementById('tattooBodyTypeSelect');
      const body_type = bodyTypeSelect ? parseInt(bodyTypeSelect.value) : 51;
      
      const compMethodSelect = document.getElementById('tattooCompMethodSelect');
      const comp_method = compMethodSelect ? parseInt(compMethodSelect.value) : 1;
      
      const authorInput = document.getElementById('tattooAuthorInput');
      const author = authorInput ? authorInput.value.trim() : 'Creator';
      if (author) {
          localStorage.setItem('tattooAuthorName', author);
      }

      const swatch_color = swatchHex ? swatchHex.value.trim() : (swatchPicker ? swatchPicker.value : '#000000');

      // Read thumbnails if provided
      let male_thumbnail_b64 = null;
      let female_thumbnail_b64 = null;

      function readFileAsDataURL(file) {
        return new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = e => resolve(e.target.result);
          reader.onerror = e => reject(e);
          reader.readAsDataURL(file);
        });
      }

      if (cbMale?.checked) {
        const fileInput = document.getElementById('tattooMaleThumbnail');
        if (fileInput && fileInput.files.length > 0) {
          male_thumbnail_b64 = await readFileAsDataURL(fileInput.files[0]);
        }
      }
      if (cbFemale?.checked) {
        const fileInput = document.getElementById('tattooFemaleThumbnail');
        if (fileInput && fileInput.files.length > 0) {
          female_thumbnail_b64 = await readFileAsDataURL(fileInput.files[0]);
        }
      }
      
      let chosenPath = null;
      if (window.electronAPI && typeof window.electronAPI.saveFile === 'function') {
        const cleanAuthor = (author && author.trim()) ? author.trim().replace(/[\\/:*?"<>|]/g, '_') : 'Creator';
        const defaultName = `${cleanAuthor}_Tattoo_${Date.now().toString().slice(-6)}.package`;
        try {
          chosenPath = await window.electronAPI.saveFile({
            title: window.t ? window.t('tattoo.save_dialog_title') : 'Сохранить мод татуировки',
            defaultPath: defaultName,
            filters: [
              { name: 'Sims 4 Package (*.package)', extensions: ['package'] },
              { name: 'All Files (*.*)', extensions: ['*'] }
            ]
          });
          if (!chosenPath) {
            return;
          }
        } catch (e) {
          console.warn('electronAPI.saveFile failed, falling back to server dialog:', e);
        }
      }

      modal.style.display = 'none';
      
      const exportBtn = document.getElementById('btnTattooExportBtm');
      const oldText = exportBtn ? exportBtn.textContent : '';
      if (exportBtn) exportBtn.textContent = window.t ? window.t('tattoo.export_saving') : 'Сохранение...';
      
      fetch('/api/tattoo/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          image: currentTattooDataURL,
          ages_flags: ages_flags,
          gender_flags: gender_flags,
          body_type: body_type,
          composition_method: comp_method,
          author: author,
          swatch_color: swatch_color,
          male_thumbnail: male_thumbnail_b64,
          female_thumbnail: female_thumbnail_b64,
          out_file: chosenPath
        })
      }).then(r => r.json()).then(res => {
        if (exportBtn) exportBtn.textContent = oldText;
        if (res.canceled || (res.error && (res.error.includes('отменено') || res.error.toLowerCase().includes('cancel')))) {
          return;
        }
        if (res.error) {
          if (res.locked && typeof window.showFileOpError === 'function') {
            window.showFileOpError(res, (window.t ? window.t('settings.status_err_prefix') : 'Ошибка: ') + res.error, { action: 'change' });
          } else {
            showTattooAlert((window.t ? window.t('settings.status_err_prefix') : 'Ошибка: ') + res.error, true);
          }
        } else {
          showTattooAlert(window.t ? window.t('tattoo.success_save_msg') : 'Мод татуировки успешно сохранён!', false);
        }
      }).catch(err => {
        if (exportBtn) exportBtn.textContent = oldText;
        showTattooAlert((window.t ? window.t('tattoo.err_net_fail') : 'Сбой сети: ') + err, true);
      });
    });
  }

  // Tattoo 2D Canvas Controls Hint Toggle
  const hintEl = document.getElementById('tattooControlsHint');
  const hintToggleBtn = document.getElementById('tattooControlsHintToggle');
  const hintContent = document.getElementById('tattooControlsHintContent');

  if (hintToggleBtn && hintContent && hintEl) {
    const isExpanded = localStorage.getItem('zs_tattoo_hint_expanded') === 'true';
    if (isExpanded) {
      hintEl.classList.add('expanded');
      hintContent.hidden = false;
    }

    hintToggleBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const currentlyOpen = hintEl.classList.contains('expanded');
      if (currentlyOpen) {
        hintEl.classList.remove('expanded');
        hintContent.hidden = true;
        localStorage.setItem('zs_tattoo_hint_expanded', 'false');
      } else {
        hintEl.classList.add('expanded');
        hintContent.hidden = false;
        localStorage.setItem('zs_tattoo_hint_expanded', 'true');
      }
    });
  }
});
