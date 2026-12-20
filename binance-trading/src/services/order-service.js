/**
 * Order Service
 * 
 * Places and manages orders on Binance.
 * All orders are validated against TradeLimits before submission.
 * Withdrawal is NOT supported — this service only places spot buy/sell orders.
 */

const EventEmitter = require('events');

class OrderService extends EventEmitter {
  constructor(binanceClient, tradeLimits, featureToggle, auditLogger) {
    super();
    this.binance = binanceClient;
    this.tradeLimits = tradeLimits;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this._orders = new Map(); // orderId -> order record
  }

  /**
   * Place a spot buy or sell order.
   * @param {object} params - { symbol, side, type, quantityUsdt, price?, quantity? }
   * side: 'BUY' or 'SELL'
   * type: 'MARKET' or 'LIMIT'
   * quantityUsdt: USDT amount (for MARKET buy) — converted to asset quantity if price known
   */
  async placeOrder(params) {
    // 1. Check feature is active
    const ftState = this.featureToggle.getState('botTrading');
    if (!ftState.active) {
      const err = new Error('Bot trading feature is not active. Enable it first via feature toggle.');
      await this.audit.log('order_rejected', {
        reason: 'feature_not_active',
        feature: 'botTrading',
        params,
      });
      throw err;
    }

    // 2. Validate against trade limits
    const symbol = params.symbol;
    const side = params.side;
    const quantityUsdt = Number(params.quantityUsdt || params.quantity || 0);

    const validation = this.tradeLimits.validateTrade({
      symbol,
      side,
      quantityUsdt,
      orderType: params.type,
    });

    if (!validation.allowed) {
      await this.audit.log('order_rejected', {
        reason: 'trade_limit',
        detail: validation.reason,
        params,
      });
      throw new Error(validation.reason);
    }

    // 3. Build Binance order params
    const binanceParams = {
      symbol: symbol.replace('/', ''),
      side,
      type: params.type,
    };

    if (params.type === 'MARKET') {
      if (side === 'BUY' && params.quantityUsdt) {
        // MARKET BUY uses quoteOrderQty (USDT amount)
        binanceParams.quoteOrderQty = String(quantityUsdt);
      } else if (params.quantity) {
        binanceParams.quantity = String(params.quantity);
      } else {
        throw new Error('MARKET order requires quantityUsdt (for BUY) or quantity (for SELL)');
      }
    } else if (params.type === 'LIMIT') {
      if (!params.price || !params.quantity) {
        throw new Error('LIMIT order requires price and quantity');
      }
      binanceParams.quantity = String(params.quantity);
      binanceParams.price = String(params.price);
      binanceParams.timeInForce = 'GTC';
    } else {
      throw new Error(`Unsupported order type: ${params.type}`);
    }

    // 4. Place order via Binance
    let binanceResult;
    try {
      binanceResult = await this.binance.placeOrder(binanceParams);
    } catch (err) {
      await this.audit.log('order_failed', {
        reason: 'binance_error',
        detail: err.message,
        params: binanceParams,
      });
      throw err;
    }

    // 5. Track the order
    const orderRecord = {
      id: String(binanceResult.orderId),
      clientOrderId: binanceResult.clientOrderId,
      symbol: binanceResult.symbol,
      side: binanceResult.side,
      type: binanceParams.type,
      quantity: binanceParams.quantity || binanceParams.quoteOrderQty,
      price: binanceParams.price,
      status: binanceResult.status,
      binanceResult,
      createdAt: new Date().toISOString(),
    };
    this._orders.set(orderRecord.id, orderRecord);
    this.tradeLimits.trackOpenOrder(orderRecord.id, orderRecord);

    // 6. Emit and audit
    this.emit('orderPlaced', orderRecord);
    await this.audit.log('order_placed', {
      orderId: orderRecord.id,
      symbol,
      side,
      type: params.type,
      quantityUsdt,
      status: binanceResult.status,
    });

    return orderRecord;
  }

  /**
   * Cancel an open order.
   */
  async cancelOrder(symbol, orderId) {
    try {
      const result = await this.binance.cancelOrder(symbol, orderId);
      this._orders.delete(orderId);
      this.tradeLimits.releaseOpenOrder(orderId);
      this.emit('orderCancelled', { orderId, symbol, result });
      await this.audit.log('order_cancelled', { orderId, symbol });
      return result;
    } catch (err) {
      await this.audit.log('order_cancel_failed', { orderId, symbol, detail: err.message });
      throw err;
    }
  }

  /**
   * Get order status from Binance and update local tracking.
   */
  async getOrderStatus(symbol, orderId) {
    const result = await this.binance.getOrder(symbol, orderId);
    const local = this._orders.get(orderId);
    if (local) {
      local.status = result.status;
      local.updatedAt = new Date().toISOString();
      if (result.status === 'FILLED' || result.status === 'CANCELED' || result.status === 'EXPIRED') {
        this._orders.delete(orderId);
        this.tradeLimits.releaseOpenOrder(orderId);
        // Record PnL estimate if filled (simplified)
        if (result.status === 'FILLED') {
          this.tradeLimits.recordTradeResult({ pnlUsdt: 0 }); // PnL calculation requires price tracking
        }
        this.emit('orderUpdated', { ...local, status: result.status });
      }
    }
    return result;
  }

  /**
   * Get all open orders.
   */
  async getOpenOrders(symbol) {
    const results = await this.binance.getOpenOrders(symbol);
    return results;
  }

  /**
   * Get local order history.
   */
  getLocalOrders() {
    return Array.from(this._orders.values());
  }

  isFeatureActive() {
    const state = this.featureToggle.getState('botTrading');
    return state.active;
  }
}

module.exports = OrderService;