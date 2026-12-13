/**
 * Binance Trading Integration — Main Entry Point (Professional Edition)
 * 
 * Initializes ALL components:
 *  - Binance API client (Spot, Futures, Options, Margin, etc.)
 *  - All market services (Spot, Futures USDS-M, Futures COIN-M, Options,
 *    Margin, Portfolio Margin, Algo Trading, Copy Trading, Staking,
 *    Simple Earn, Crypto Loan, VIP Loan, Binance Pay, Web3, Agentic Wallet,
 *    Prediction Trading)
 *  - Feature toggles, Trade limits, Audit logger, Balance sync
 * 
 * Mode: testnet by default. Live trading requires explicit user approval.
 * Withdrawal is permanently disabled.
 */

const path = require('path');
const BinanceClient = require('../api/binance-client');
const FeatureToggle = require('./feature-toggle');
const TradeLimits = require('./trade-limits');
const AuditLogger = require('../audit/audit-logger');
const BalanceSync = require('../services/balance-sync');
const OrderService = require('../services/order-service');
const EarnService = require('../services/earn-service');

// All market services
const FuturesService = require('../services/futures-service');
const OptionsService = require('../services/options-service');
const MarginService = require('../services/margin-service');
const PortfolioMarginService = require('../services/portfolio-margin-service');
const AlgoTradingService = require('../services/algo-trading-service');
const CopyTradingService = require('../services/copy-trading-service');
const StakingService = require('../services/staking-service');
const SimpleEarnService = require('../services/simple-earn-service');
const CryptoLoanService = require('../services/crypto-loan-service');
const VipLoanService = require('../services/vip-loan-service');
const BinancePayService = require('../services/binance-pay-service');
const Web3Service = require('../services/web3-service');
const AgenticWalletService = require('../services/agentic-wallet-service');
const PredictionService = require('../services/prediction-service');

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

    // Initialize core components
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

    // Initialize all market services
    this.futuresService = new FuturesService(
      this.binance, this.featureToggle, this.audit, this.tradeLimits
    );
    this.optionsService = new OptionsService(
      this.binance, this.featureToggle, this.audit, this.tradeLimits
    );
    this.marginService = new MarginService(
      this.binance, this.featureToggle, this.audit, this.tradeLimits
    );
    this.portfolioMarginService = new PortfolioMarginService(
      this.binance, this.featureToggle, this.audit, this.tradeLimits
    );
    this.algoTradingService = new AlgoTradingService(
      this.binance, this.featureToggle, this.audit, this.tradeLimits
    );
    this.copyTradingService = new CopyTradingService(
      this.binance, this.featureToggle, this.audit, this.tradeLimits
    );
    this.stakingService = new StakingService(
      this.binance, this.featureToggle, this.audit
    );
    this.simpleEarnService = new SimpleEarnService(
      this.binance, this.featureToggle, this.audit
    );
    this.cryptoLoanService = new CryptoLoanService(
      this.binance, this.featureToggle, this.audit
    );
    this.vipLoanService = new VipLoanService(
      this.binance, this.featureToggle, this.audit
    );
    this.binancePayService = new BinancePayService(
      this.binance, this.featureToggle, this.audit
    );
    this.web3Service = new Web3Service(
      this.binance, this.featureToggle, this.audit
    );
    this.agenticWalletService = new AgenticWalletService(
      this.binance, this.featureToggle, this.audit
    );
    this.predictionService = new PredictionService(
      this.binance, this.featureToggle, this.audit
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
        accountType: account.accountType,
      });
    } catch (err) {
      await this.audit.log('account_check_failed', { error: err.message });
      throw new Error(`Cannot access Binance account: ${err.message}. Verify API key permissions.`);
    }

    // Set feature active states based on verified Binance permissions
    const canTrade = account.canTrade === true;

    // Request ALL features as user wants them all activated
    for (const featureName of Object.keys(this.featureToggle.getAllStates())) {
      this.featureToggle.setRequested(featureName, true);
    }

    // Core trading features (depend on spot trading capability)
    this.featureToggle.setActive('botTrading', canTrade, 'Spot trading verified via canTrade flag');
    this.featureToggle.setActive('spotTrading', canTrade, 'Spot trading verified');
    this.featureToggle.setActive('coinConversion', canTrade, 'Spot trading verified for coin conversion');
    this.featureToggle.setActive('realtimeDataVisuals', canTrade, 'Spot trading verified for realtime data visuals');

    // Task rewards — custom feature, no external permission needed
    this.featureToggle.setActive('taskRewards', true, 'Task rewards feature enabled');

    // Start balance sync service
    this.balanceSync.start();

    // Check permissions for all market services and set active states
    const permissionChecks = await this._checkAllPermissions();
    
    // Set active states based on actual Binance permissions
    this.featureToggle.setActive('futuresUsdsTrading', permissionChecks.futuresUsds, 'USDS-M Futures permission verified');
    this.featureToggle.setActive('futuresCoinTrading', permissionChecks.futuresCoin, 'COIN-M Futures permission verified');
    this.featureToggle.setActive('optionsTrading', permissionChecks.options, 'Options permission verified');
    this.featureToggle.setActive('marginTrading', permissionChecks.margin, 'Margin permission verified');
    this.featureToggle.setActive('portfolioMarginTrading', permissionChecks.portfolioMargin, 'Portfolio Margin permission verified');
    this.featureToggle.setActive('portfolioMarginProTrading', permissionChecks.portfolioMarginPro, 'Portfolio Margin Pro permission verified');
    this.featureToggle.setActive('algoTrading', permissionChecks.algo, 'Algo Trading permission verified');
    this.featureToggle.setActive('copyTrading', permissionChecks.copy, 'Copy Trading permission verified');
    this.featureToggle.setActive('staking', permissionChecks.staking, 'Staking permission verified');
    this.featureToggle.setActive('simpleEarn', permissionChecks.simpleEarn, 'Simple Earn permission verified');
    this.featureToggle.setActive('cryptoLoan', permissionChecks.cryptoLoan, 'Crypto Loan permission verified');
    this.featureToggle.setActive('vipLoan', permissionChecks.vipLoan, 'VIP Loan permission verified');
    this.featureToggle.setActive('binancePay', permissionChecks.binancePay, 'Binance Pay permission verified');
    this.featureToggle.setActive('web3Dapp', permissionChecks.web3, 'Web3 DApp permission verified');
    this.featureToggle.setActive('binanceWeb3Connect', permissionChecks.web3, 'Web3 Connect permission verified');
    this.featureToggle.setActive('agenticWallet', permissionChecks.agenticWallet, 'Agentic Wallet permission verified');
    this.featureToggle.setActive('predictionTrading', permissionChecks.prediction, 'Prediction Trading permission verified');

    this._initialized = true;
    await this.audit.log('integration_initialized', {
      mode: this.mode,
      features: this.featureToggle.getAllStates(),
    });

    return this;
  }

  /**
   * Check permissions for all market services.
   */
  async _checkAllPermissions() {
    const checks = {};

    // Futures
    try {
      const futPerms = await this.futuresService.checkPermissions();
      checks.futuresUsds = futPerms.futuresUsds || false;
      checks.futuresCoin = futPerms.futuresCoin || false;
    } catch (e) {
      checks.futuresUsds = false;
      checks.futuresCoin = false;
    }

    // Options
    try {
      const optPerms = await this.optionsService.checkPermissions();
      checks.options = optPerms.hasOptions || false;
    } catch (e) {
      checks.options = false;
    }

    // Margin
    try {
      const margPerms = await this.marginService.checkPermissions();
      checks.margin = margPerms.hasMargin || false;
    } catch (e) {
      checks.margin = false;
    }

    // Portfolio Margin
    try {
      const pmPerms = await this.portfolioMarginService.checkPermissions();
      checks.portfolioMargin = pmPerms.hasPortfolioMargin || false;
      checks.portfolioMarginPro = pmPerms.hasPortfolioMargin || false;
    } catch (e) {
      checks.portfolioMargin = false;
      checks.portfolioMarginPro = false;
    }

    // Algo Trading
    try {
      const algoPerms = await this.algoTradingService.checkPermissions();
      checks.algo = algoPerms.hasAlgo || false;
    } catch (e) {
      checks.algo = false;
    }

    // Copy Trading
    try {
      const copyPerms = await this.copyTradingService.checkPermissions();
      checks.copy = copyPerms.hasCopy || false;
    } catch (e) {
      checks.copy = false;
    }

    // Staking
    try {
      const stakePerms = await this.stakingService.checkPermissions();
      checks.staking = stakePerms.hasStaking || false;
    } catch (e) {
      checks.staking = false;
    }

    // Simple Earn
    try {
      const earnPerms = await this.simpleEarnService.checkPermissions();
      checks.simpleEarn = earnPerms.hasEarn || false;
    } catch (e) {
      checks.simpleEarn = false;
    }

    // Crypto Loan
    try {
      const loanPerms = await this.cryptoLoanService.checkPermissions();
      checks.cryptoLoan = loanPerms.hasLoan || false;
    } catch (e) {
      checks.cryptoLoan = false;
    }

    // VIP Loan
    try {
      const vipPerms = await this.vipLoanService.checkPermissions();
      checks.vipLoan = vipPerms.hasVipLoan || false;
    } catch (e) {
      checks.vipLoan = false;
    }

    // Binance Pay
    try {
      const payPerms = await this.binancePayService.checkPermissions();
      checks.binancePay = payPerms.hasPay || false;
    } catch (e) {
      checks.binancePay = false;
    }

    // Web3
    try {
      const web3Perms = await this.web3Service.checkPermissions();
      checks.web3 = web3Perms.hasWeb3 || false;
    } catch (e) {
      checks.web3 = false;
    }

    // Agentic Wallet
    try {
      const agentPerms = await this.agenticWalletService.checkPermissions();
      checks.agenticWallet = agentPerms.hasAgentic || false;
    } catch (e) {
      checks.agenticWallet = false;
    }

    // Prediction Trading
    try {
      const predPerms = await this.predictionService.checkPermissions();
      checks.prediction = predPerms.hasPrediction || false;
    } catch (e) {
      checks.prediction = false;
    }

    return checks;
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

  /**
   * Get all service instances for advanced access.
   */
  getServices() {
    return {
      binance: this.binance,
      featureToggle: this.featureToggle,
      tradeLimits: this.tradeLimits,
      audit: this.audit,
      balanceSync: this.balanceSync,
      orderService: this.orderService,
      earnService: this.earnService,
      futuresService: this.futuresService,
      optionsService: this.optionsService,
      marginService: this.marginService,
      portfolioMarginService: this.portfolioMarginService,
      algoTradingService: this.algoTradingService,
      copyTradingService: this.copyTradingService,
      stakingService: this.stakingService,
      simpleEarnService: this.simpleEarnService,
      cryptoLoanService: this.cryptoLoanService,
      vipLoanService: this.vipLoanService,
      binancePayService: this.binancePayService,
      web3Service: this.web3Service,
      agenticWalletService: this.agenticWalletService,
      predictionService: this.predictionService,
    };
  }
}

module.exports = BinanceTradingIntegration;