/**
 * Feature Toggle System
 * 
 * Each feature tracks two states:
 *  - requested: what the user asked for via UI toggle
 *  - active: whether the backend has it actually enabled
 * 
 * A feature is only "active" when BOTH:
 *  1. The user has requested it (requested = true)
 *  2. The backend can actually enable it (Binance permissions, connection, etc.)
 * 
 * This ensures the UI never shows a feature as active when it isn't.
 */

const config = require('../config/config');

class FeatureToggle {
  constructor() {
    this.features = { ...config.features };
    this._changeListeners = [];
  }

  /**
   * Get the current state of a feature.
   * Returns { requested, active, reason }
   */
  getState(featureName) {
    const feature = this.features[featureName];
    if (!feature) {
      return { requested: false, active: false, reason: 'Unknown feature' };
    }
    return {
      requested: feature.requested,
      active: feature.active,
      reason: feature.active ? undefined : this._inactiveReason(featureName),
    };
  }

  /**
   * Get all feature states.
   */
  getAllStates() {
    const result = {};
    for (const name of Object.keys(this.features)) {
      result[name] = this.getState(name);
    }
    return result;
  }

  /**
   * User requests a feature be turned on or off.
   * This only sets requested = true/false. Active state is updated
   * separately by the backend when it can actually enable/disable.
   */
  async setRequested(featureName, requested) {
    const feature = this.features[featureName];
    if (!feature) {
      throw new Error(`Unknown feature: ${featureName}`);
    }

    const prevRequested = feature.requested;
    feature.requested = !!requested;

    // Re-evaluate active state
    this._evaluateActive(featureName);

    this._notifyListeners(featureName, {
      requested: feature.requested,
      active: feature.active,
      prevRequested,
    });

    return this.getState(featureName);
  }

  /**
   * Backend updates the active state of a feature based on real conditions.
   * Called by services after they successfully connect/disconnect.
   */
  setActive(featureName, active, reason) {
    const feature = this.features[featureName];
    if (!feature) {
      throw new Error(`Unknown feature: ${featureName}`);
    }

    const prevActive = feature.active;
    feature.active = !!active;
    if (reason) feature._lastReason = reason;

    this._notifyListeners(featureName, {
      requested: feature.requested,
      active: feature.active,
      prevActive,
    });

    return this.getState(featureName);
  }

  /**
   * Check if a feature can actually be active.
   * A feature is active only when requested AND backend can support it.
   */
  _evaluateActive(featureName) {
    const feature = this.features[featureName];
    if (!feature.requested) {
      feature.active = false;
      return;
    }

    // If requested, attempt to activate. The actual activation depends
    // on the service layer (Binance connection, permissions, etc.).
    // This method just marks it as "pending activation" until the
    // service layer confirms via setActive().
    // Default: not active until service confirms.
    // (Services call setActive(true) when they successfully connect.)
  }

  _inactiveReason(featureName) {
    const feature = this.features[featureName];
    if (!feature.requested) {
      return 'Not requested by user';
    }
    return 'Backend not yet activated (awaiting service connection or Binance permissions)';
  }

  onChange(listener) {
    this._changeListeners.push(listener);
    return () => {
      this._changeListeners = this._changeListeners.filter(l => l !== listener);
    };
  }

  _notifyListeners(featureName, state) {
    for (const listener of this._changeListeners) {
      try { listener(featureName, state); } catch (e) {
        console.error('Feature toggle listener error:', e.message);
      }
    }
  }
}

module.exports = FeatureToggle;