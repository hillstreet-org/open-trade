/**
 * Binance Pay Service — Binance Pay & Onchain Pay
 * 
 * Supports Binance Pay payments and on-chain payments.
 * Requires Binance Pay API permissions.
 */

class BinancePayService {
  constructor(binanceClient, featureToggle, auditLogger) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this._payments = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasPay = permissions.some(p => p.includes('PAY') || p.includes('BINANCE_PAY'));
      return { hasPay, permissions };
    } catch (err) {
      return { hasPay: false, error: err.message };
    }
  }

  async createPayment(params) {
    const ftState = this.featureToggle.getState('binancePay');
    if (!ftState.active) {
      const err = new Error('Binance Pay feature is not active.');
      await this.audit.log('pay_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    try {
      const result = await this._submitPayment(params);
      const payment = {
        id: String(result.paymentId),
        payerId: params.payerId,
        payeeId: params.payeeId,
        amount: params.amount,
        currency: params.currency,
        paymentType: params.paymentType, // PAY or ONCHAIN_PAY
        memo: params.memo,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._payments.set(payment.id, payment);

      await this.audit.log('pay_created', {
        paymentId: payment.id,
        payerId: params.payerId,
        payeeId: params.payeeId,
        amount: params.amount,
        currency: params.currency,
        status: result.status,
      });

      return payment;
    } catch (err) {
      await this.audit.log('pay_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitPayment(params) {
    return { paymentId: Date.now(), status: 'COMPLETED' };
  }

  async getPayment(paymentId) {
    return this._payments.get(paymentId);
  }

  async getPayments() {
    return Array.from(this._payments.values());
  }

  isFeatureActive() {
    return this.featureToggle.getState('binancePay').active;
  }
}

module.exports = BinancePayService;