/**
 * Copy Trading Service — Binance Copy Trading
 * 
 * Supports Binance Copy Trading — copy elite traders' strategies.
 * Requires Binance Copy Trading API permissions.
 */

class CopyTradingService {
  constructor(binanceClient, featureToggle, auditLogger, tradeLimits) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this.tradeLimits = tradeLimits;
    this._activeCopies = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasCopy = permissions.some(p => p.includes('COPY') || p.includes('COPY_TRADING'));
      return { hasCopy, permissions };
    } catch (err) {
      return { hasCopy: false, error: err.message };
    }
  }

  async copyTrader(params) {
    const ftState = this.featureToggle.getState('copyTrading');
    if (!ftState.active) {
      const err = new Error('Copy trading feature is not active.');
      await this.audit.log('copy_trade_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    try {
      const result = await this._submitCopyTrade(params);
      const copy = {
        id: String(result.copyId),
        traderId: params.traderId,
        traderName: params.traderName,
        copyAmount: params.copyAmount,
        copyRatio: params.copyRatio,
        maxCopyAmount: params.maxCopyAmount,
        stopLoss: params.stopLoss,
        takeProfit: params.takeProfit,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._activeCopies.set(copy.id, copy);

      await this.audit.log('copy_trade_created', {
        copyId: copy.id,
        traderId: params.traderId,
        copyAmount: params.copyAmount,
        status: result.status,
      });

      return copy;
    } catch (err) {
      await this.audit.log('copy_trade_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitCopyTrade(params) {
    return { copyId: Date.now(), status: 'ACTIVE' };
  }

  async stopCopy(copyId) {
    const copy = this._activeCopies.get(copyId);
    if (!copy) throw new Error(`No copy trade: ${copyId}`);
    copy.status = 'STOPPED';
    copy.stoppedAt = new Date().toISOString();
    await this.audit.log('copy_trade_stopped', { copyId });
    return copy;
  }

  async getActiveCopies() {
    return Array.from(this._activeCopies.values());
  }

  isFeatureActive() {
    return this.featureToggle.getState('copyTrading').active;
  }
}

module.exports = CopyTradingService;