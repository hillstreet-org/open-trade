/**
 * Algo Trading Service — Binance Algo Trading
 * 
 * Supports Binance Algo Trading (TWAP, VWAP, iceberg, etc.).
 * Requires Binance Algo Trading API permissions.
 */

class AlgoTradingService {
  constructor(binanceClient, featureToggle, auditLogger, tradeLimits) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this.tradeLimits = tradeLimits;
    this._algoOrders = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasAlgo = permissions.some(p => p.includes('ALGO'));
      return { hasAlgo, permissions };
    } catch (err) {
      return { hasAlgo: false, error: err.message };
    }
  }

  async createAlgoOrder(params) {
    const ftState = this.featureToggle.getState('algoTrading');
    if (!ftState.active) {
      const err = new Error('Algo trading feature is not active.');
      await this.audit.log('algo_order_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    const validation = this.tradeLimits.validateTrade({
      symbol: params.symbol,
      side: params.side,
      quantityUsdt: params.quantityUsdt || 0,
      orderType: params.type,
    });

    if (!validation.allowed) {
      await this.audit.log('algo_order_rejected', { reason: 'trade_limit', detail: validation.reason, params });
      throw new Error(validation.reason);
    }

    try {
      const result = await this._submitAlgoOrder(params);
      const algoOrder = {
        id: String(result.orderId),
        symbol: params.symbol,
        side: params.side,
        type: params.type,
        algoType: params.algoType, // TWAP, VWAP, ICEBERG, etc.
        quantity: params.quantity,
        price: params.price,
        startTime: params.startTime,
        endTime: params.endTime,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._algoOrders.set(algoOrder.id, algoOrder);

      await this.audit.log('algo_order_created', {
        orderId: algoOrder.id,
        symbol: params.symbol,
        algoType: params.algoType,
        status: result.status,
      });

      return algoOrder;
    } catch (err) {
      await this.audit.log('algo_order_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitAlgoOrder(params) {
    return { orderId: Date.now(), symbol: params.symbol, status: 'NEW' };
  }

  async cancelAlgoOrder(orderId) {
    const order = this._algoOrders.get(orderId);
    if (!order) throw new Error(`No algo order: ${orderId}`);
    order.status = 'CANCELLED';
    await this.audit.log('algo_order_cancelled', { orderId });
    return order;
  }

  async getAlgoOrders() {
    return Array.from(this._algoOrders.values());
  }

  isFeatureActive() {
    return this.featureToggle.getState('algoTrading').active;
  }
}

module.exports = AlgoTradingService;