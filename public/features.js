/**
 * ZS SIMS 4 VIEWER - Feature Flags & Edition Management Engine
 * Handles Public vs Beta (Supporter) editions, feature gating, and UI visibility.
 */

(function () {
  'use strict';

  const EDITIONS = {
    PUBLIC: 'public',
    BETA: 'beta'
  };

  const APP_FEATURES = {
    TATTOO_STUDIO: { id: 'tattoo_studio', tier: EDITIONS.PUBLIC },
    BULK_MERGE: { id: 'bulk_merge', tier: EDITIONS.PUBLIC },
    POSES: { id: 'poses', tier: EDITIONS.BETA },
    GROUND_GRID: { id: 'ground_grid', tier: EDITIONS.BETA },
    MANNEQUIN_SETTINGS: { id: 'mannequin_settings', tier: EDITIONS.BETA }
  };

  // Current edition state (default to 'beta' for local dev)
  let currentEdition = EDITIONS.BETA;
  let editionMeta = { edition: EDITIONS.BETA, name: 'Beta (Supporter Edition)' };

  function applyEditionClasses(edition) {
    const isBeta = edition === EDITIONS.BETA;
    const isPublic = edition === EDITIONS.PUBLIC;

    if (document.documentElement) {
      document.documentElement.classList.toggle('edition-beta', isBeta);
      document.documentElement.classList.toggle('edition-public', isPublic);
    }
    if (document.body) {
      document.body.classList.toggle('edition-beta', isBeta);
      document.body.classList.toggle('edition-public', isPublic);
    }
  }

  function applyFeatureVisibility() {
    applyEditionClasses(currentEdition);

    // Toggle feature-disabled-hidden CSS class on elements with data-feature
    document.querySelectorAll('[data-feature]').forEach(el => {
      const featId = el.getAttribute('data-feature');
      if (featId) {
        el.classList.toggle('feature-disabled-hidden', !isFeatureEnabled(featId));
      }
    });
  }

  function isFeatureEnabled(featureId) {
    if (!featureId) return true;
    const key = String(featureId).toUpperCase();
    const feature = APP_FEATURES[key] || Object.values(APP_FEATURES).find(f => f.id.toLowerCase() === featureId.toLowerCase());
    
    if (!feature) {
      // If feature is not registered, allow by default
      return true;
    }

    if (feature.tier === EDITIONS.BETA) {
      return currentEdition === EDITIONS.BETA;
    }

    return true;
  }

  function isBetaEdition() {
    return currentEdition === EDITIONS.BETA;
  }

  function getAppEdition() {
    return currentEdition;
  }

  function setAppEdition(edition) {
    if (edition !== EDITIONS.PUBLIC && edition !== EDITIONS.BETA) {
      console.warn(`[Features] Invalid edition '${edition}', defaulting to 'beta'`);
      edition = EDITIONS.BETA;
    }
    currentEdition = edition;
    editionMeta.edition = edition;
    applyFeatureVisibility();
    window.dispatchEvent(new CustomEvent('app-edition-changed', { detail: { edition } }));
  }

  // Load edition from edition.json
  async function loadEditionConfig() {
    try {
      const res = await fetch('/edition.json?t=' + Date.now());
      if (res.ok) {
        const data = await res.json();
        if (data && data.edition) {
          editionMeta = data;
          currentEdition = data.edition.toLowerCase() === 'public' ? EDITIONS.PUBLIC : EDITIONS.BETA;
        }
      }
    } catch (e) {
      console.warn('[Features] edition.json could not be loaded, using default beta:', e);
    }
    applyFeatureVisibility();
  }

  // Initial immediate setup
  applyEditionClasses(currentEdition);
  loadEditionConfig();

  // Re-apply when DOM is ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      applyFeatureVisibility();
    });
  } else {
    applyFeatureVisibility();
  }

  // Expose API globally
  window.EDITIONS = EDITIONS;
  window.APP_FEATURES = APP_FEATURES;
  window.getAppEdition = getAppEdition;
  window.isBetaEdition = isBetaEdition;
  window.isFeatureEnabled = isFeatureEnabled;
  window.setAppEdition = setAppEdition;
  window.applyFeatureVisibility = applyFeatureVisibility;
  window.loadEditionConfig = loadEditionConfig;
})();
