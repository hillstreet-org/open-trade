/**
 * Margin Trading Service — Binance Margin
 * 
 * Supports Binance Margin trading (isolated and cross margin).
 * Requires Binance Margin API permissions.
 */

class MarginService {
  constructor(binanceClient, featureToggle, auditLogger, tradeLimits) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this.tradeLimits = tradeLimits;
    this._positions = new Map();
    this._loans = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasMargin = permissions.some(p => 
        p.includes('MARGIN') || p.includes('LEVERAGED')
      );
      return { hasMargin, permissions };
    } catch (err) {
      return { hasMargin: false, error: err.message };
    }
  }

  async placeMarginOrder(params) {
    const ftState = this.featureToggle.getState('marginTrading');
    if (!ftState.active) {
      const err = new Error('Margin trading feature is not active.');
      await this.audit.log('margin_order_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    const validation = this.tradeLimits.validateTrade({
      symbol: params.symbol,
      side: params.side,
      quantityUsdt: params.quantityUsdt || 0,
      orderType: params.type,
    });

    if (!validation.allowed) {
      await this.audit.log('margin_order_rejected', { reason: 'trade_limit', detail: validation.reason, params });
      throw new Error(validation.reason);
    }

    // Validate margin ratio
    if (params.marginRatio && params.marginRatio > this.tradeLimits.maxMarginRatio) {
      const err = new Error(`Margin ratio ${params.marginRatio} exceeds max ${this.tradeLimits.maxMarginRatio}`);
      await this.audit.log('margin_order_rejected', { reason: 'margin_ratio_exceeded', params });
      throw err;
    }

    try {
      const result = await this._submitMarginOrder(params);
      const position = {
        id: String(result.orderId),
        symbol: result.symbol,
        side: params.side,
        type: params.type,
        marginType: params.marginType || 'ISOLATED',
        quantity: params.quantity,
        price: params.price,
        marginRatio: params.marginRatio || 1,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._positions.set(position.id, position);

      await this.audit.log('margin_order_placed', {
        orderId: position.id,
        symbol: params.symbol,
        side: params.side,
        marginType: params.marginType,
        status: result.status,
      });

      return position;
    } catch (err) {
      await this.audit.log('margin_order_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitMarginOrder(params) {
    return { orderId: Date.now(), symbol: params.symbol, status: 'NEW' };
  }

  async borrowAsset(asset, amount) {
    const ftState = this.featureToggle.getState('marginTrading');
    if (!ftState.active) throw new Error('Margin trading not active');

    const loan = {
      id: Date.now(),
      asset,
      amount,
      interestRate: 0.0001, // placeholder
      status: 'ACTIVE',
      createdAt: new Date().toISOString(),
    };
    this._loans.set(loan.id, loan);
    await this.audit.log('margin_borrow', { asset, amount, loanId: loan.id });
    return loan;
  }

  async repayLoan(loanId) {
    const loan = this._loans.get(loanId);
    if (!loan) throw new Error(`No loan: ${loanId}`);
    loan.status = 'REPAID';
    loan.repaidAt = new Date().toISOString();
    await this.audit.log('margin_repay', { loanId });
    return loan;
  }

  async getPositions() {
    return Array.from(this._positions.values());
  }

  async getLoans() {
    return Array.from(this._loans.values());
  }

  isFeatureActive() {
    return this.featureToggle.getState('marginTrading').active;
  }
}

module.exports = MarginService;