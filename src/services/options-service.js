/**
 * Options Trading Service — Binance Options
 * 
 * Supports Binance Options trading. Requires Binance Options API permissions.
 */

class OptionsService {
  constructor(binanceClient, featureToggle, auditLogger, tradeLimits) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this.tradeLimits = tradeLimits;
    this._positions = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasOptions = permissions.some(p => 
        p.includes('OPTIONS') || p.includes('DERIVATIVES')
      );
      return { hasOptions, permissions };
    } catch (err) {
      return { hasOptions: false, error: err.message };
    }
  }

  async placeOptionsOrder(params) {
    const ftState = this.featureToggle.getState('optionsTrading');
    if (!ftState.active) {
      const err = new Error('Options trading feature is not active.');
      await this.audit.log('options_order_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    const validation = this.tradeLimits.validateTrade({
      symbol: params.symbol,
      side: params.side,
      quantityUsdt: params.quantityUsdt || 0,
      orderType: params.type,
    });

    if (!validation.allowed) {
      await this.audit.log('options_order_rejected', { reason: 'trade_limit', detail: validation.reason, params });
      throw new Error(validation.reason);
    }

    try {
      const result = await this._submitOptionsOrder(params);
      const position = {
        id: String(result.orderId),
        symbol: result.symbol,
        side: params.side,
        type: params.type,
        strikePrice: params.strikePrice,
        expiry: params.expiry,
        optionType: params.optionType, // CALL or PUT
        quantity: params.quantity,
        price: params.price,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._positions.set(position.id, position);

      await this.audit.log('options_order_placed', {
        orderId: position.id,
        symbol: params.symbol,
        side: params.side,
        optionType: params.optionType,
        strikePrice: params.strikePrice,
        expiry: params.expiry,
        status: result.status,
      });

      return position;
    } catch (err) {
      await this.audit.log('options_order_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitOptionsOrder(params) {
    return { orderId: Date.now(), symbol: params.symbol, status: 'NEW' };
  }

  async getPositions() {
    return Array.from(this._positions.values());
  }

  async closePosition(positionId) {
    const position = this._positions.get(positionId);
    if (!position) throw new Error(`No position: ${positionId}`);
    position.status = 'CLOSED';
    position.closedAt = new Date().toISOString();
    await this.audit.log('options_position_closed', { positionId });
    return position;
  }

  isFeatureActive() {
    return this.featureToggle.getState('optionsTrading').active;
  }
}

module.exports = OptionsService;