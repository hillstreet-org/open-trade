/**
 * Balance Sync Service
 * 
 * Polls Binance account for realtime balance updates.
 * Emits balance changes to listeners.
 * Only reads balances — never modifies funds.
 */

const EventEmitter = require('events');

class BalanceSync extends EventEmitter {
  constructor(binanceClient, featureToggle, options = {}) {
    super();
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.intervalMs = options.intervalMs || 30000;
    this._timer = null;
    this._running = false;
    this._lastBalances = null;
  }

  /**
   * Start periodic balance polling.
   */
  start() {
    if (this._running) return;
    this._running = true;
    this._poll();
    this._timer = setInterval(() => this._poll(), this.intervalMs);
    this.featureToggle.setActive('realtimeBalanceSync', true, 'Balance sync service started');
  }

  /**
   * Stop polling.
   */
  stop() {
    this._running = false;
    if (this._timer) {
      clearInterval(this._timer);
      this._timer = null;
    }
    this.featureToggle.setActive('realtimeBalanceSync', false, 'Balance sync service stopped');
  }

  /**
   * Fetch balances once (on-demand).
   */
  async fetchOnce() {
    try {
      const balances = await this.binance.getAllBalances();
      const totalUsdt = this._estimateTotalUsdt(balances);
      const result = {
        timestamp: new Date().toISOString(),
        balances,
        totalUsdt,
        source: 'binance',
      };
      this._lastBalances = result;
      this.emit('balanceUpdate', result);
      return result;
    } catch (err) {
      this.emit('balanceError', err);
      throw err;
    }
  }

  /**
   * Internal poll cycle.
   */
  async _poll() {
    if (!this._running) return;
    try {
      await this.fetchOnce();
    } catch (err) {
      console.error('[BalanceSync] Poll error:', err.message);
    }
  }

  /**
   * Rough estimate of total portfolio value in USDT.
   * Only counts USDT directly; other assets need price conversion.
   */
  _estimateTotalUsdt(balances) {
    const usdt = balances.find(b => b.asset === 'USDT');
    return usdt ? parseFloat(usdt.free) + parseFloat(usdt.locked) : 0;
  }

  getLastBalances() {
    return this._lastBalances;
  }
}

module.exports = BalanceSync;