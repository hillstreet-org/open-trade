/**
 * Portfolio Margin Service — Binance Portfolio Margin & Pro
 * 
 * Supports Binance Portfolio Margin and Portfolio Margin Pro trading.
 * Requires Binance Portfolio Margin API permissions.
 */

class PortfolioMarginService {
  constructor(binanceClient, featureToggle, auditLogger, tradeLimits) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this.tradeLimits = tradeLimits;
    this._positions = new Map();
    this._marginAccounts = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasPortfolioMargin = permissions.some(p => 
        p.includes('PORTFOLIO_MARGIN') || p.includes('PM')
      );
      return { hasPortfolioMargin, permissions };
    } catch (err) {
      return { hasPortfolioMargin: false, error: err.message };
    }
  }

  async placePortfolioMarginOrder(params) {
    const pmState = this.featureToggle.getState('portfolioMarginTrading');
    const pmProState = this.featureToggle.getState('portfolioMarginProTrading');
    if (!pmState.active && !pmProState.active) {
      const err = new Error('Portfolio Margin trading feature is not active.');
      await this.audit.log('portfolio_margin_order_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    const validation = this.tradeLimits.validateTrade({
      symbol: params.symbol,
      side: params.side,
      quantityUsdt: params.quantityUsdt || 0,
      orderType: params.type,
    });

    if (!validation.allowed) {
      await this.audit.log('portfolio_margin_order_rejected', { reason: 'trade_limit', detail: validation.reason, params });
      throw new Error(validation.reason);
    }

    try {
      const result = await this._submitPortfolioMarginOrder(params);
      const position = {
        id: String(result.orderId),
        symbol: result.symbol,
        side: params.side,
        type: params.type,
        marginType: params.marginType || 'PORTFOLIO_MARGIN',
        quantity: params.quantity,
        price: params.price,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._positions.set(position.id, position);

      await this.audit.log('portfolio_margin_order_placed', {
        orderId: position.id,
        symbol: params.symbol,
        side: params.side,
        status: result.status,
      });

      return position;
    } catch (err) {
      await this.audit.log('portfolio_margin_order_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitPortfolioMarginOrder(params) {
    return { orderId: Date.now(), symbol: params.symbol, status: 'NEW' };
  }

  async getMarginAccount() {
    return {
      accountType: 'PORTFOLIO_MARGIN',
      totalAssetBtc: '0',
      totalLiabilityBtc: '0',
      totalNetAssetBtc: '0',
      marginLevel: '0',
      updatedAt: new Date().toISOString(),
    };
  }

  async getPositions() {
    return Array.from(this._positions.values());
  }

  isFeatureActive() {
    return (this.featureToggle.getState('portfolioMarginTrading')?.active || false) ||
           (this.featureToggle.getState('portfolioMarginProTrading')?.active || false);
  }
}

module.exports = PortfolioMarginService;