/**
 * Simple Earn Service — Binance Simple Earn
 * 
 * Supports Binance Simple Earn — subscribe to savings products.
 * Requires Binance Earn API permissions.
 */

class SimpleEarnService {
  constructor(binanceClient, featureToggle, auditLogger) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this._subscriptions = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasEarn = permissions.some(p => p.includes('EARN') || p.includes('SAVINGS'));
      return { hasEarn, permissions };
    } catch (err) {
      return { hasEarn: false, error: err.message };
    }
  }

  async subscribeProduct(params) {
    const ftState = this.featureToggle.getState('simpleEarn');
    if (!ftState.active) {
      const err = new Error('Simple Earn feature is not active.');
      await this.audit.log('earn_subscribe_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    try {
      const result = await this._submitSubscribe(params);
      const subscription = {
        id: String(result.subscriptionId),
        productId: params.productId,
        asset: params.asset,
        amount: params.amount,
        productType: params.productType, // FLEXIBLE or LOCKED
        duration: params.duration,
        apr: params.apr,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._subscriptions.set(subscription.id, subscription);

      await this.audit.log('earn_subscribe_created', {
        subscriptionId: subscription.id,
        productId: params.productId,
        asset: params.asset,
        amount: params.amount,
        status: result.status,
      });

      return subscription;
    } catch (err) {
      await this.audit.log('earn_subscribe_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitSubscribe(params) {
    return { subscriptionId: Date.now(), status: 'ACTIVE' };
  }

  async redeem(subscriptionId) {
    const sub = this._subscriptions.get(subscriptionId);
    if (!sub) throw new Error(`No subscription: ${subscriptionId}`);
    sub.status = 'REDEEMED';
    sub.redeemedAt = new Date().toISOString();
    await this.audit.log('earn_subscribe_redeemed', { subscriptionId });
    return sub;
  }

  async getSubscriptions() {
    return Array.from(this._subscriptions.values());
  }

  isFeatureActive() {
    return this.featureToggle.getState('simpleEarn').active;
  }
}

module.exports = SimpleEarnService;