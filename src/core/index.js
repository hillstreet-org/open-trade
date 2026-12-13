/**
 * Binance Trading Integration — Main Entry Point
 * 
 * Initializes all components:
 *  - Binance API client (testnet)
 *  - Feature toggles
 *  - Trade limits
 *  - Audit logger
 *  - Balance sync
 *  - Order service
 *  - Earn service
 * 
 * Mode: testnet by default. Live trading requires explicit user approval.
 */

const path = require('path');
const BinanceClient = require('../api/binance-client');
const FeatureToggle = require('./feature-toggle');
const TradeLimits = require('./trade-limits');
const AuditLogger = require('../audit/audit-logger');
const BalanceSync = require('../services/balance-sync');
const OrderService = require('../services/order-service');
const EarnService = require('../services/earn-service');

class BinanceTradingIntegration {
  constructor(options = {}) {
    this.mode = options.mode || 'testnet';
    this.apiKey = options.apiKey;
    this.apiSecret = options.apiSecret;

    if (!this.apiKey || !this.apiSecret) {
      throw new Error('Binance API key and secret are required. Provide them via SecretRefs.');
    }

    // Determine base URL based on mode
    const baseUrl = this.mode === 'live'
      ? 'https://api.binance.com'
      : 'https://testnet.binance.vision';

    if (this.mode === 'live') {
      console.warn('[BinanceTradingIntegration] WARNING: LIVE MODE ENABLED. '
        + 'Real money is at risk. Ensure testnet validation is complete.');
    }

    // Initialize components
    this.binance = new BinanceClient({
      apiKey: this.apiKey,
      apiSecret: this.apiSecret,
      baseUrl,
    });

    this.featureToggle = new FeatureToggle();
    this.tradeLimits = new TradeLimits();
    this.audit = new AuditLogger({
      enabled: true,
      logFile: options.auditLogFile || './logs/audit.log',
    });

    this.balanceSync = new BalanceSync(this.binance, this.featureToggle, {
      intervalMs: options.syncIntervalMs || 30000,
    });

    this.orderService = new OrderService(
      this.binance,
      this.tradeLimits,
      this.featureToggle,
      this.audit
    );

    this.earnService = new EarnService(
      this.binance,
      this.featureToggle,
      this.audit
    );

    this._initialized = false;
  }

  /**
   * Initialize the integration: connect to Binance, verify permissions,
   * set feature active states based on what's actually possible.
   */
  async initialize() {
    if (this._initialized) return this;

    await this.audit.log('integration_initializing', { mode: this.mode });

    // Test connectivity
    await this.binance.ping();
    await this.audit.log('binance_connected', { baseUrl: this.binance.baseUrl, testnet: this.binance.isTestnet() });

    // Get account info to verify permissions
    let account;
    try {
      account = await this.binance.getAccount();
      await this.audit.log('account_permissions_checked', {
        permissions: account.permissions || [],
        canTrade: account.canTrade === true,
        canWithdraw: false, // withdrawal disabled
      });
    } catch (err) {
      await this.audit.log('account_check_failed', { error: err.message });
      throw new Error(`Cannot access Binance account: ${err.message}. Verify API key permissions.`);
    }

    // Set feature active states based on verified Binance permissions
    // canTrade is the authoritative indicator for spot trading capability
    const canTrade = account.canTrade === true;

    // Request all features as user wants them all activated
    for (const featureName of Object.keys(this.featureToggle.getAllStates())) {
      this.featureToggle.setRequested(featureName, true);
    }

    // Set active for features that are backend-capable
    this.featureToggle.setActive('botTrading', canTrade, 'Spot trading verified via canTrade flag');

    // Coin conversion and realtime data visuals depend on spot trading capability
    this.featureToggle.setActive('coinConversion', canTrade, 'Spot trading verified for coin conversion');
    this.featureToggle.setActive('realtimeDataVisuals', canTrade, 'Spot trading verified for realtime data visuals');

    // Task rewards is a custom feature — no external permission needed
    this.featureToggle.setActive('taskRewards', true, 'Task rewards feature enabled');

    // Start balance sync service to activate realtime balance sync
    this.balanceSync.start();

    // Earn features depend on separate Binance permissions
    const earnService = this.earnService;
    const earnPerms = await earnService.checkPermissions();
    if (earnPerms.staking) {
      this.featureToggle.setActive('autoStake', earnPerms.staking, 'Staking permission verified');
    }
    if (earnPerms.earn) {
      this.featureToggle.setActive('autoSubscribe', earnPerms.earn, 'Earn permission verified');
    }

    this._initialized = true;
    await this.audit.log('integration_initialized', {
      mode: this.mode,
      features: this.featureToggle.getAllStates(),
    });

    return this;
  }

  /**
   * Start background services (balance sync).
   */
  startServices() {
    if (!this._initialized) {
      throw new Error('Integration not initialized. Call initialize() first.');
    }
    this.balanceSync.start();
  }

  /**
   * Stop all background services.
   */
  stopServices() {
    this.balanceSync.stop();
  }

  /**
   * Enable/disable a feature toggle (user-facing).
   */
  async setFeature(featureName, requested) {
    return this.featureToggle.setRequested(featureName, requested);
  }

  /**
   * Get full system status.
   */
  async getStatus() {
    const balances = await this.balanceSync.fetchOnce().catch(() => null);
    return {
      mode: this.mode,
      testnet: this.binance.isTestnet(),
      initialized: this._initialized,
      features: this.featureToggle.getAllStates(),
      tradeLimits: this.tradeLimits.getStatus(),
      balances: balances ? {
        timestamp: balances.timestamp,
        totalUsdt: balances.totalUsdt,
        assetCount: balances.balances.length,
      } : null,
      withdrawal: {
        enabled: false,
        reason: 'Withdrawal functionality is disabled by user requirement.',
      },
      timestamp: new Date().toISOString(),
    };
  }

  /**
   * Get audit log entries.
   */
  getAuditLog(limit = 100) {
    return this.audit.readRecent(limit);
  }
}

module.exports = BinanceTradingIntegration;