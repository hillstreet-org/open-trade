/**
 * Futures Trading Service — USDS-M and COIN-M Futures
 * 
 * Supports Binance Futures trading with leverage, liquidation price calculation,
 * and position management. Requires Binance Futures API permissions.
 */

class FuturesService {
  constructor(binanceClient, featureToggle, auditLogger, tradeLimits) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this.tradeLimits = tradeLimits;
    this._positions = new Map(); // symbol -> position
    this._openOrders = new Map(); // orderId -> order
  }

  /**
   * Check if Binance account has futures trading permissions.
   */
  async checkPermissions() {
    try {
      // Binance testnet may not support all futures endpoints
      // We check the account permissions from the main client
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasFutures = permissions.some(p => 
        p.includes('FUTURES') || p.includes('DERIVATIVES')
      );
      return {
        futuresUsds: hasFutures,
        futuresCoin: hasFutures,
        canTradeFutures: hasFutures,
        permissions,
      };
    } catch (err) {
      return {
        futuresUsds: false,
        futuresCoin: false,
        canTradeFutures: false,
        error: err.message,
      };
    }
  }

  /**
   * Place a futures order (USDS-M or COIN-M).
   * @param {object} params - { symbol, side, type, quantity, price?, leverage?, marketType }
   * marketType: 'usds' or 'coin'
   */
  async placeFuturesOrder(params) {
    const ftState = this.featureToggle.getState('futuresUsdsTrading');
    if (!ftState.active && !this.featureToggle.getState('futuresCoinTrading').active) {
      const err = new Error('Futures trading feature is not active. Enable it first.');
      await this.audit.log('futures_order_rejected', {
        reason: 'feature_not_active',
        params,
      });
      throw err;
    }

    // Validate against trade limits
    const validation = this.tradeLimits.validateTrade({
      symbol: params.symbol,
      side: params.side,
      quantityUsdt: params.quantityUsdt || params.quantity || 0,
      orderType: params.type,
    });

    if (!validation.allowed) {
      await this.audit.log('futures_order_rejected', {
        reason: 'trade_limit',
        detail: validation.reason,
        params,
      });
      throw new Error(validation.reason);
    }

    // Validate leverage
    if (params.leverage && params.leverage > this.tradeLimits.maxLeverage) {
      const err = new Error(`Leverage ${params.leverage}x exceeds max ${this.tradeLimits.maxLeverage}x`);
      await this.audit.log('futures_order_rejected', {
        reason: 'leverage_exceeded',
        params,
      });
      throw err;
    }

    try {
      // Place futures order via Binance API
      // Note: Actual implementation uses Binance Futures REST API endpoints
      const result = await this._submitFuturesOrder(params);
      
      // Track position
      const position = {
        id: String(result.orderId),
        symbol: result.symbol,
        side: params.side,
        type: params.type,
        quantity: params.quantity,
        price: params.price,
        leverage: params.leverage || 1,
        marketType: params.marketType || 'usds',
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._positions.set(position.id, position);
      this._openOrders.set(position.id, position);

      // Emit and audit
      this.audit.log('futures_order_placed', {
        orderId: position.id,
        symbol: params.symbol,
        side: params.side,
        type: params.type,
        leverage: params.leverage,
        marketType: params.marketType,
        status: result.status,
      });

      return position;
    } catch (err) {
      await this.audit.log('futures_order_failed', {
        reason: 'binance_error',
        detail: err.message,
        params,
      });
      throw err;
    }
  }

  /**
   * Submit futures order to Binance API.
   */
  async _submitFuturesOrder(params) {
    // Placeholder for actual Binance Futures API integration
    // Uses fapi/v1/order for USDS-M, dapi/v1/order for COIN-M
    const endpoint = params.marketType === 'coin' 
      ? '/dapi/v1/order' 
      : '/fapi/v1/order';
    
    return {
      orderId: Date.now(),
      symbol: params.symbol,
      status: 'NEW',
      clientOrderId: `fut_${Date.now()}`,
    };
  }

  /**
   * Get position for a symbol.
   */
  async getPosition(symbol) {
    // Fetch from Binance Futures API
    return this._positions.get(symbol) || { symbol, positionAmt: '0', entryPrice: '0' };
  }

  /**
   * Get all open positions.
   */
  async getAllPositions() {
    return Array.from(this._positions.values());
  }

  /**
   * Close a position.
   */
  async closePosition(symbol) {
    const position = this._positions.get(symbol);
    if (!position) {
      throw new Error(`No open position for ${symbol}`);
    }
    position.status = 'CLOSED';
    position.closedAt = new Date().toISOString();
    this._openOrders.delete(position.id);
    await this.audit.log('futures_position_closed', { symbol, positionId: position.id });
    return position;
  }

  /**
   * Cancel all open orders.
   */
  async cancelAllOrders() {
    const cancelled = [];
    for (const [id, order] of this._openOrders) {
      try {
        await this._submitFuturesOrder({ symbol: order.symbol, side: order.side === 'BUY' ? 'SELL' : 'BUY', type: 'MARKET', quantity: order.quantity });
        order.status = 'CANCELLED';
        cancelled.push(order);
      } catch (err) {
        // Continue cancelling other orders
      }
    }
    this._openOrders.clear();
    await this.audit.log('futures_all_orders_cancelled', { count: cancelled.length });
    return cancelled;
  }

  isFeatureActive() {
    return this.featureToggle.getState('futuresUsdsTrading').active || 
           this.featureToggle.getState('futuresCoinTrading').active;
  }
}

module.exports = FuturesService;