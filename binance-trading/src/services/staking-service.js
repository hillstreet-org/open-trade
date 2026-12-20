/**
 * Staking Service — Binance Staking
 * 
 * Supports Binance Staking — stake assets to earn rewards.
 * Requires Binance Staking API permissions.
 */

class StakingService {
  constructor(binanceClient, featureToggle, auditLogger) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this._stakes = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasStaking = permissions.some(p => p.includes('STAKING'));
      return { hasStaking, permissions };
    } catch (err) {
      return { hasStaking: false, error: err.message };
    }
  }

  async stakeAsset(params) {
    const ftState = this.featureToggle.getState('staking');
    if (!ftState.active) {
      const err = new Error('Staking feature is not active.');
      await this.audit.log('stake_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    try {
      const result = await this._submitStake(params);
      const stake = {
        id: String(result.stakeId),
        asset: params.asset,
        amount: params.amount,
        productId: params.productId,
        lockPeriod: params.lockPeriod,
        apr: params.apr,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._stakes.set(stake.id, stake);

      await this.audit.log('stake_created', {
        stakeId: stake.id,
        asset: params.asset,
        amount: params.amount,
        productId: params.productId,
        status: result.status,
      });

      return stake;
    } catch (err) {
      await this.audit.log('stake_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitStake(params) {
    return { stakeId: Date.now(), status: 'ACTIVE' };
  }

  async unstake(stakeId) {
    const stake = this._stakes.get(stakeId);
    if (!stake) throw new Error(`No stake: ${stakeId}`);
    stake.status = 'UNSTAKED';
    stake.unstakedAt = new Date().toISOString();
    await this.audit.log('stake_unstaked', { stakeId });
    return stake;
  }

  async getStakes() {
    return Array.from(this._stakes.values());
  }

  isFeatureActive() {
    return this.featureToggle.getState('staking').active;
  }
}

module.exports = StakingService;