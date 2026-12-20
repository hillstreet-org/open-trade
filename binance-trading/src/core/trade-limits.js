/**
 * Trade Limits — Backend-Enforced
 * 
 * These limits are enforced in CODE, not just displayed in the UI.
 * Every trade order is validated against these limits before being
 * submitted to Binance. Limits can be updated by the user but are
 * always enforced server-side.
 */

const config = require('../config/config');

class TradeLimits {
  constructor() {
    this.limits = { ...config.tradeLimits };
    this._dailyLoss = 0; // tracked in memory; resets daily
    this._lastResetDate = new Date().toDateString();
    this._openOrders = new Map(); // orderId -> order
    this._changeListeners = [];
  }

  /**
   * Reset daily tracking if it's a new day.
   */
  _checkDailyReset() {
    const today = new Date().toDateString();
    if (today !== this._lastResetDate) {
      this._dailyLoss = 0;
      this._lastResetDate = today;
    }
  }

  /**
   * Validate a proposed trade against all limits.
   * Returns { allowed: boolean, reason?: string }
   */
  validateTrade({ symbol, side, quantityUsdt, orderType }) {
    this._checkDailyReset();

    // Check max position size
    if (quantityUsdt > this.limits.maxPositionSizeUsdt) {
      return {
        allowed: false,
        reason: `Order size ${quantityUsdt} USDT exceeds max position size ${this.limits.maxPositionSizeUsdt} USDT`,
      };
    }

    // Check min order size
    if (quantityUsdt < this.limits.minOrderSizeUsdt) {
      return {
        allowed: false,
        reason: `Order size ${quantityUsdt} USDT below min order size ${this.limits.minOrderSizeUsdt} USDT`,
      };
    }

    // Check max open orders
    if (this._openOrders.size >= this.limits.maxOpenOrders) {
      return {
        allowed: false,
        reason: `Max open orders (${this.limits.maxOpenOrders}) reached`,
      };
    }

    // Check max daily loss
    if (this._dailyLoss >= this.limits.maxDailyLossUsdt) {
      return {
        allowed: false,
        reason: `Max daily loss (${this.limits.maxDailyLossUsdt} USDT) reached`,
      };
    }

    // Check symbol is in allowed pairs
    const symbolKey = symbol.replace('/', '');
    if (!this.limits.allowedPairs.includes(symbol) && !this._isAllowedPair(symbolKey)) {
      return {
        allowed: false,
        reason: `Pair ${symbol} not in allowed pairs list`,
      };
    }

    return { allowed: true };
  }

  _isAllowedPair(symbolKey) {
    return this.limits.allowedPairs.includes(symbolKey) ||
           this.limits.allowedPairs.includes(symbolKey.replace('/', ''));
  }

  /**
   * Record a completed trade that results in a loss.
   * Updates daily loss tracking.
   */
  recordTradeResult({ pnlUsdt }) {
    this._checkDailyReset();
    if (pnlUsdt < 0) {
      this._dailyLoss += Math.abs(pnlUsdt);
    }
  }

  /**
   * Track an open order.
   */
  trackOpenOrder(orderId, order) {
    this._openOrders.set(orderId, order);
  }

  /**
   * Release a tracked open order (filled or cancelled).
   */
  releaseOpenOrder(orderId) {
    this._openOrders.delete(orderId);
  }

  /**
   * Get current limit status.
   */
  getStatus() {
    this._checkDailyReset();
    return {
      maxPositionSizeUsdt: this.limits.maxPositionSizeUsdt,
      maxDailyLossUsdt: this.limits.maxDailyLossUsdt,
      maxOpenOrders: this.limits.maxOpenOrders,
      minOrderSizeUsdt: this.limits.minOrderSizeUsdt,
      currentDailyLossUsdt: this._dailyLoss,
      remainingDailyLossUsdt: Math.max(0, this.limits.maxDailyLossUsdt - this._dailyLoss),
      openOrdersCount: this._openOrders.size,
      openOrderSlots: Math.max(0, this.limits.maxOpenOrders - this._openOrders.size),
      allowedPairs: [...this.limits.allowedPairs],
    };
  }

  /**
   * Update a limit value. Validates the new value is sane.
   */
  updateLimit(key, value) {
    const numericKeys = [
      'maxPositionSizeUsdt', 'maxDailyLossUsdt', 'maxOpenOrders',
      'minOrderSizeUsdt', 'maxSlippagePercent',
    ];

    if (numericKeys.includes(key)) {
      const numVal = Number(value);
      if (isNaN(numVal) || numVal <= 0) {
        throw new Error(`Invalid value for ${key}: ${value}`);
      }
      this.limits[key] = numVal;
    } else if (key === 'allowedPairs') {
      if (!Array.isArray(value)) {
        throw new Error('allowedPairs must be an array');
      }
      this.limits.allowedPairs = value;
    } else {
      throw new Error(`Unknown limit key: ${key}`);
    }

    return this.getStatus();
  }

  onChange(listener) {
    this._changeListeners.push(listener);
    return () => {
      this._changeListeners = this._changeListeners.filter(l => l !== listener);
    };
  }
}

module.exports = TradeLimits;