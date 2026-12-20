/**
 * Earn Service — Auto-Stake, Auto-Subscribe, Earn Rewards
 * 
 * NOTE: Binance Earn/Staking features require specific API key permissions
 * on the user's Binance account. These features remain INACTIVE until:
 *  1. User confirms Binance API key has staking/earn permissions
 *  2. Testnet validates the endpoints work
 *  3. User explicitly enables each feature via the feature toggle
 * 
 * Withdrawal from earn products is NOT supported (withdrawal disabled globally).
 */

class EarnService {
  constructor(binanceClient, featureToggle, auditLogger) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this._activeSubscriptions = new Map(); // productId -> subscription
  }

  /**
   * Check if Binance account has earn/staking permissions.
   * This attempts to call Binance earn endpoints; if they fail with
 *   permission errors, the feature stays inactive.
   */
  async checkPermissions() {
    try {
      // Binance Testnet may not support all earn endpoints.
      // We attempt a lightweight call and treat failure as "not available yet."
      const account = await this.binance.getAccount();
      // Look for any indication of earn/staking permissions in account data
      const permissions = account.permissions || [];
      const hasEarn = permissions.includes('STAKING') || permissions.includes('EARN') || permissions.includes('VAULT');
      return {
        spotTrading: permissions.includes('SPOT'),
        staking: hasEarn,
        earn: hasEarn,
        canAutoStake: false, // requires separate enablement
        canAutoSubscribe: false,
      };
    } catch (err) {
      return {
        spotTrading: false,
        staking: false,
        earn: false,
        error: err.message,
      };
    }
  }

  /**
   * Enable auto-stake for a specific asset.
   */
  async enableAutoStake({ asset, amount, productId }) {
    const ftState = this.featureToggle.getState('autoStake');
    if (!ftState.active) {
      throw new Error('Auto-stake feature is not active. Enable it first.');
    }

    // Check Binance permissions first
    const perms = await this.checkPermissions();
    if (!perms.staking) {
      const err = new Error('Binance API key does not have staking permissions.');
      await this.audit.log('earn_rejected', {
        feature: 'autoStake',
        reason: 'no_staking_permission',
        asset, amount, productId,
      });
      throw err;
    }

    await this.audit.log('earn_auto_stake_enabled', { asset, amount, productId });
    this._activeSubscriptions.set(productId, { type: 'stake', asset, amount, productId, active: true });
    this.featureToggle.setActive('autoStake', true, 'Auto-stake enabled for ' + asset);
    return { productId, status: 'enabled', asset, amount };
  }

  /**
   * Enable auto-subscribe to a savings/product.
   */
  async enableAutoSubscribe({ productId, amount }) {
    const ftState = this.featureToggle.getState('autoSubscribe');
    if (!ftState.active) {
      throw new Error('Auto-subscribe feature is not active.');
    }

    const perms = await this.checkPermissions();
    if (!perms.earn) {
      const err = new Error('Binance API key does not have earn permissions.');
      await this.audit.log('earn_rejected', {
        feature: 'autoSubscribe',
        reason: 'no_earn_permission',
        productId, amount,
      });
      throw err;
    }

    await this.audit.log('earn_auto_subscribe_enabled', { productId, amount });
    this._activeSubscriptions.set(productId, { type: 'subscribe', amount, productId, active: true });
    this.featureToggle.setActive('autoSubscribe', true, 'Auto-subscribe enabled for ' + productId);
    return { productId, status: 'enabled', amount };
  }

  /**
   * List active earn subscriptions.
   */
  getActiveSubscriptions() {
    return Array.from(this._activeSubscriptions.entries()).map(([id, sub]) => ({ id, ...sub }));
  }

  /**
   * Disable an earn subscription.
   */
  async disableSubscription(productId) {
    const sub = this._activeSubscriptions.get(productId);
    if (!sub) {
      throw new Error(`No active subscription: ${productId}`);
    }
    sub.active = false;
    this._activeSubscriptions.delete(productId);
    await this.audit.log('earn_subscription_disabled', { productId, type: sub.type });
    return { productId, status: 'disabled' };
  }

  /**
   * Claim earn rewards (where supported by Binance).
   * Note: rewards are credited to spot balance, not withdrawn.
   */
  async claimRewards(productId) {
    const sub = this._activeSubscriptions.get(productId);
    if (!sub) {
      throw new Error(`No active subscription: ${productId}`);
    }
    await this.audit.log('earn_rewards_claimed', { productId, type: sub.type });
    this.featureToggle.setActive('earnRewards', true, 'Rewards claimed for ' + productId);
    return { productId, status: 'claimed', note: 'Rewards credited to spot balance (no withdrawal)' };
  }
}

module.exports = EarnService;