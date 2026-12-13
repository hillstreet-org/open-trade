/**
 * Binance Trading Integration - Professional Configuration
 * 
 * Supports ALL Binance markets: Spot, Futures (USDS-M, COIN-M), Options,
 * Margin, Portfolio Margin, Algo Trading, Copy Trading, Staking, Earn,
 * Crypto Loan, VIP Loan, Binance Pay, Web3, Agentic Wallet, and more.
 * 
 * Withdrawal is explicitly DISABLED and will not be enabled.
 */

const config = {
  // Binance API credentials (stored in OpenClaw secret store, not here)
  binance: {
    apiKeyRef: '${secret:BINANCE_API_KEY}',
    apiSecretRef: '${secret:BINANCE_API_SECRET}',
    // Base URLs for all Binance markets.
    // `baseUrl` is derived from `mode` at the bottom of this file so that
    // testnet mode can never silently point at the production endpoint.
    baseUrl: 'https://testnet.binance.vision',
    testnetBaseUrl: 'https://testnet.binance.vision',
    liveBaseUrl: 'https://api.binance.com',
    // Market-specific base URLs
    markets: {
      spot: 'https://api.binance.com',
      futuresUsds: 'https://fapi.binance.com',
      futuresCoin: 'https://dapi.binance.com',
      options: 'https://vapi.binance.com',
      margin: 'https://api.binance.com',
      portfolioMargin: 'https://api.binance.com',
      staking: 'https://api.binance.com',
      simpleEarn: 'https://api.binance.com',
      cryptoLoan: 'https://api.binance.com',
      vipLoan: 'https://api.binance.com',
      binancePay: 'https://api.binance.com',
      web3: 'https://api.binance.com',
      agenticWallet: 'https://api.binance.com',
      algoTrading: 'https://api.binance.com',
      copyTrading: 'https://api.binance.com',
    },
    websocketUrl: 'wss://stream.binance.com:9443',
    testnetWebsocketUrl: 'wss://testnet.binance.vision/ws',
    // REST API rate limits
    rateLimit: {
      requestsPerMinute: 1200,
      ordersPerSecond: 10,
    },
  },

  // Mode: 'testnet' | 'live'. Defaults to testnet. Never default to live.
  mode: process.env.BINANCE_MODE || 'testnet',

  // Withdrawal is permanently disabled. This is not configurable.
  withdrawal: {
    enabled: false,
    reason: 'User requirement: withdrawal functionality excluded from this integration.',
  },

  // Feature toggles — ALL Binance markets supported
  // Each feature has:
  //  - requested: what the user asked for (UI setting)
  //  - active: whether the backend has it actually enabled (depends on Binance permissions)
  features: {
    // Core Trading
    botTrading: { requested: true, active: false },
    spotTrading: { requested: true, active: false },
    futuresUsdsTrading: { requested: true, active: false },
    futuresCoinTrading: { requested: true, active: false },
    optionsTrading: { requested: true, active: false },
    marginTrading: { requested: true, active: false },
    portfolioMarginTrading: { requested: true, active: false },
    portfolioMarginProTrading: { requested: true, active: false },
    algoTrading: { requested: true, active: false },
    copyTrading: { requested: true, active: false },
    spotBlockMatching: { requested: true, active: false },
    
    // Investment & Services
    staking: { requested: true, active: false },
    simpleEarn: { requested: true, active: false },
    advancedEarn: { requested: true, active: false },
    cryptoLoan: { requested: true, active: false },
    vipLoan: { requested: true, active: false },
    institutionalLoan: { requested: true, active: false },
    rebate: { requested: true, active: false },
    binancePay: { requested: true, active: false },
    binancePayOnchain: { requested: true, active: false },
    
    // Web3 & DApps
    web3Dapp: { requested: true, active: false },
    binanceWeb3Connect: { requested: true, active: false },
    taskVerification: { requested: true, active: false },
    openPlatform: { requested: true, active: false },
    agenticWallet: { requested: true, active: false },
    walletSkills: { requested: true, active: false },
    predictionTrading: { requested: true, active: false },
    
    // Institutional
    subAccount: { requested: true, active: false },
    binanceLink: { requested: true, active: false },
    vipService: { requested: true, active: false },
    portfolioAccount: { requested: true, active: false },
    linkPlus: { requested: true, active: false },
    
    // AI Agent & Automation
    autoStake: { requested: true, active: false },
    autoSubscribe: { requested: true, active: false },
    earnRewards: { requested: true, active: false },
    taskRewards: { requested: true, active: false },
    realtimeBalanceSync: { requested: true, active: false },
    coinConversion: { requested: true, active: false },
    realtimeDataVisuals: { requested: true, active: false },
    agenticAiTrading: { requested: true, active: false },
    selfLearning: { requested: true, active: false },
    autoDecisionMaking: { requested: true, active: false },
    profitablePriority: { requested: true, active: false },
  },

  // Backend-enforced trade limits (enforced in code, not just UI)
  tradeLimits: {
    maxPositionSizeUsdt: 10000,        // max USDT per single trade
    maxDailyLossUsdt: 5000,            // max USDT loss per day
    maxOpenOrders: 50,                 // max simultaneous open orders
    minOrderSizeUsdt: 5,               // min USDT per trade
    maxSlippagePercent: 2.0,           // max allowed slippage %
    maxLeverage: 125,                  // max leverage for futures
    maxMarginRatio: 0.5,               // max margin ratio for margin trading
    allowedPairs: [
      // Spot pairs — two-way
      'BTC/USDT', 'USDT/BTC', 'ETH/USDT', 'USDT/ETH', 'BNB/USDT', 'USDT/BNB',
      'SOL/USDT', 'USDT/SOL', 'ADA/USDT', 'USDT/ADA', 'XRP/USDT', 'USDT/XRP',
      'DOGE/USDT', 'USDT/DOGE', 'TRX/USDT', 'USDT/TRX', 'TON/USDT', 'USDT/TON',
      'DOT/USDT', 'USDT/DOT', 'LINK/USDT', 'USDT/LINK', 'MATIC/USDT', 'USDT/MATIC',
      'ETH/BTC', 'BTC/ETH', 'BNB/BTC', 'BTC/BNB', 'SOL/BTC', 'BTC/SOL',
      'ADA/BTC', 'BTC/ADA', 'XRP/BTC', 'BTC/XRP', 'DOGE/BTC', 'BTC/DOGE',
      'BNB/ETH', 'ETH/BNB', 'SOL/BNB', 'BNB/SOL', 'ADA/BNB', 'BNB/ADA',
      'BTC/USDC', 'USDC/BTC', 'ETH/USDC', 'USDC/ETH', 'BNB/USDC', 'USDC/BNB',
      'SOL/USDC', 'USDC/SOL', 'ADA/USDC', 'USDC/ADA', 'XRP/USDC', 'USDC/XRP',
      'BTC/EUR', 'EUR/BTC', 'ETH/EUR', 'EUR/ETH', 'BNB/EUR', 'EUR/BNB',
      'BTC/USD1', 'USD1/BTC', 'ETH/USD1', 'USD1/ETH', 'BNB/USD1', 'USD1/BNB',
      'BTC/USD', 'USD/BTC', 'ETH/USD', 'USD/ETH', 'BNB/USD', 'USD/BNB',
      'SOL/ETH', 'ETH/SOL', 'POL/BNB', 'BNB/POL',
      'USDC/USDT', 'USDT/USDC', 'USDT/USD', 'USD/USDT', 'USDC/USD', 'USD/USDC',
      // Futures pairs
      'BTC/USDT:USDT', 'ETH/USDT:USDT', 'BNB/USDT:USDT', 'SOL/USDT:USDT',
      'ADA/USDT:USDT', 'XRP/USDT:USDT', 'DOGE/USDT:USDT', 'TRX/USDT:USDT',
      'TON/USDT:USDT', 'DOT/USDT:USDT', 'LINK/USDT:USDT', 'MATIC/USDT:USDT',
      // Coin-M futures pairs
      'BTC/USD:USD', 'ETH/USD:USD', 'BNB/USD:USD', 'SOL/USD:USD',
      'ADA/USD:USD', 'XRP/USD:USD', 'DOGE/USD:USD', 'TRX/USD:USD',
    ],
  },

  // Supported conversion pairs — two-way for all major coins
  conversionPairs: [
    // BTC two-way
    { symbol: 'BTCUSDT', base: 'BTC', quote: 'USDT', label: 'BTC/USDT', market: 'spot' },
    { symbol: 'USDTBTC', base: 'USDT', quote: 'BTC', label: 'USDT/BTC', market: 'spot' },
    { symbol: 'BTCEUR', base: 'BTC', quote: 'EUR', label: 'BTC/EUR', market: 'spot' },
    { symbol: 'EURBTC', base: 'EUR', quote: 'BTC', label: 'EUR/BTC', market: 'spot' },
    { symbol: 'BTCUSD', base: 'BTC', quote: 'USD', label: 'BTC/USD', market: 'spot' },
    { symbol: 'USDBTC', base: 'USD', quote: 'BTC', label: 'USD/BTC', market: 'spot' },
    // ETH two-way
    { symbol: 'ETHUSDT', base: 'ETH', quote: 'USDT', label: 'ETH/USDT', market: 'spot' },
    { symbol: 'USDTETH', base: 'USDT', quote: 'ETH', label: 'USDT/ETH', market: 'spot' },
    { symbol: 'ETHEUR', base: 'ETH', quote: 'EUR', label: 'ETH/EUR', market: 'spot' },
    { symbol: 'EURETH', base: 'EUR', quote: 'ETH', label: 'EUR/ETH', market: 'spot' },
    { symbol: 'ETHUSD', base: 'ETH', quote: 'USD', label: 'ETH/USD', market: 'spot' },
    { symbol: 'USDETH', base: 'USD', quote: 'ETH', label: 'USD/ETH', market: 'spot' },
    // BNB two-way
    { symbol: 'BNBUSDT', base: 'BNB', quote: 'USDT', label: 'BNB/USDT', market: 'spot' },
    { symbol: 'USDTBNB', base: 'USDT', quote: 'BNB', label: 'USDT/BNB', market: 'spot' },
    { symbol: 'BNBEUR', base: 'BNB', quote: 'EUR', label: 'BNB/EUR', market: 'spot' },
    { symbol: 'EURBNB', base: 'EUR', quote: 'BNB', label: 'EUR/BNB', market: 'spot' },
    { symbol: 'BNBUSD', base: 'BNB', quote: 'USD', label: 'BNB/USD', market: 'spot' },
    { symbol: 'USDBNB', base: 'USD', quote: 'BNB', label: 'USD/BNB', market: 'spot' },
    // SOL two-way
    { symbol: 'SOLUSDT', base: 'SOL', quote: 'USDT', label: 'SOL/USDT', market: 'spot' },
    { symbol: 'USDTSOL', base: 'USDT', quote: 'SOL', label: 'USDT/SOL', market: 'spot' },
    { symbol: 'SOLEUR', base: 'SOL', quote: 'EUR', label: 'SOL/EUR', market: 'spot' },
    { symbol: 'EURSOL', base: 'EUR', quote: 'SOL', label: 'EUR/SOL', market: 'spot' },
    { symbol: 'SOLUSD', base: 'SOL', quote: 'USD', label: 'SOL/USD', market: 'spot' },
    { symbol: 'USDSOL', base: 'USD', quote: 'SOL', label: 'USD/SOL', market: 'spot' },
    // ADA two-way
    { symbol: 'ADAUSDT', base: 'ADA', quote: 'USDT', label: 'ADA/USDT', market: 'spot' },
    { symbol: 'USDTADA', base: 'USDT', quote: 'ADA', label: 'USDT/ADA', market: 'spot' },
    { symbol: 'ADAEUR', base: 'ADA', quote: 'EUR', label: 'ADA/EUR', market: 'spot' },
    { symbol: 'EURADA', base: 'EUR', quote: 'ADA', label: 'EUR/ADA', market: 'spot' },
    // XRP two-way
    { symbol: 'XRPUSDT', base: 'XRP', quote: 'USDT', label: 'XRP/USDT', market: 'spot' },
    { symbol: 'USDTXRP', base: 'USDT', quote: 'XRP', label: 'USDT/XRP', market: 'spot' },
    { symbol: 'XRPEUR', base: 'XRP', quote: 'EUR', label: 'XRP/EUR', market: 'spot' },
    { symbol: 'EURXRP', base: 'EUR', quote: 'XRP', label: 'EUR/XRP', market: 'spot' },
    // DOGE two-way
    { symbol: 'DOGEUSDT', base: 'DOGE', quote: 'USDT', label: 'DOGE/USDT', market: 'spot' },
    { symbol: 'USDTDOGE', base: 'USDT', quote: 'DOGE', label: 'USDT/DOGE', market: 'spot' },
    // TRX two-way
    { symbol: 'TRXUSDT', base: 'TRX', quote: 'USDT', label: 'TRX/USDT', market: 'spot' },
    { symbol: 'USDTTRX', base: 'USDT', quote: 'TRX', label: 'USDT/TRX', market: 'spot' },
    // TON two-way
    { symbol: 'TONUSDT', base: 'TON', quote: 'USDT', label: 'TON/USDT', market: 'spot' },
    { symbol: 'USDT.TON', base: 'USDT', quote: 'TON', label: 'USDT/TON', market: 'spot' },
    // DOT two-way
    { symbol: 'DOTUSDT', base: 'DOT', quote: 'USDT', label: 'DOT/USDT', market: 'spot' },
    { symbol: 'USDT.DOT', base: 'USDT', quote: 'DOT', label: 'USDT/DOT', market: 'spot' },
    // LINK two-way
    { symbol: 'LINKUSDT', base: 'LINK', quote: 'USDT', label: 'LINK/USDT', market: 'spot' },
    { symbol: 'USDT.LINK', base: 'USDT', quote: 'LINK', label: 'USDT/LINK', market: 'spot' },
    // MATIC two-way
    { symbol: 'MATICUSDT', base: 'MATIC', quote: 'USDT', label: 'MATIC/USDT', market: 'spot' },
    { symbol: 'USDT.MATIC', base: 'USDT', quote: 'MATIC', label: 'USDT/MATIC', market: 'spot' },
    // BTC pairs (two-way)
    { symbol: 'ETHBTC', base: 'ETH', quote: 'BTC', label: 'ETH/BTC', market: 'spot' },
    { symbol: 'BTCETH', base: 'BTC', quote: 'ETH', label: 'BTC/ETH', market: 'spot' },
    { symbol: 'BNBBTC', base: 'BNB', quote: 'BTC', label: 'BNB/BTC', market: 'spot' },
    { symbol: 'BTCBNB', base: 'BTC', quote: 'BNB', label: 'BTC/BNB', market: 'spot' },
    { symbol: 'SOLBTC', base: 'SOL', quote: 'BTC', label: 'SOL/BTC', market: 'spot' },
    { symbol: 'BTCSOL', base: 'BTC', quote: 'SOL', label: 'BTC/SOL', market: 'spot' },
    { symbol: 'ADABTC', base: 'ADA', quote: 'BTC', label: 'ADA/BTC', market: 'spot' },
    { symbol: 'BTCADA', base: 'BTC', quote: 'ADA', label: 'BTC/ADA', market: 'spot' },
    { symbol: 'XRPBTC', base: 'XRP', quote: 'BTC', label: 'XRP/BTC', market: 'spot' },
    { symbol: 'BTCXRP', base: 'BTC', quote: 'XRP', label: 'BTC/XRP', market: 'spot' },
    { symbol: 'DOGEBTC', base: 'DOGE', quote: 'BTC', label: 'DOGE/BTC', market: 'spot' },
    { symbol: 'BTCDOGE', base: 'BTC', quote: 'DOGE', label: 'BTC/DOGE', market: 'spot' },
    // USDC pairs (two-way)
    { symbol: 'BTCUSDC', base: 'BTC', quote: 'USDC', label: 'BTC/USDC', market: 'spot' },
    { symbol: 'USDCBTC', base: 'USDC', quote: 'BTC', label: 'USDC/BTC', market: 'spot' },
    { symbol: 'ETHUSDC', base: 'ETH', quote: 'USDC', label: 'ETH/USDC', market: 'spot' },
    { symbol: 'USDCETH', base: 'USDC', quote: 'ETH', label: 'USDC/ETH', market: 'spot' },
    { symbol: 'BNBUSDC', base: 'BNB', quote: 'USDC', label: 'BNB/USDC', market: 'spot' },
    { symbol: 'USDCBNB', base: 'USDC', quote: 'BNB', label: 'USDC/BNB', market: 'spot' },
    { symbol: 'SOLUSDC', base: 'SOL', quote: 'USDC', label: 'SOL/USDC', market: 'spot' },
    { symbol: 'USDCSOL', base: 'USDC', quote: 'SOL', label: 'USDC/SOL', market: 'spot' },
    { symbol: 'ADAUSDC', base: 'ADA', quote: 'USDC', label: 'ADA/USDC', market: 'spot' },
    { symbol: 'USDCADA', base: 'USDC', quote: 'ADA', label: 'USDC/ADA', market: 'spot' },
    { symbol: 'XRPUSDC', base: 'XRP', quote: 'USDC', label: 'XRP/USDC', market: 'spot' },
    { symbol: 'USDCXRP', base: 'USDC', quote: 'XRP', label: 'USDC/XRP', market: 'spot' },
    // Stablecoin pairs (two-way)
    { symbol: 'USDCUSDT', base: 'USDC', quote: 'USDT', label: 'USDC/USDT', market: 'spot' },
    { symbol: 'USDTUSDC', base: 'USDT', quote: 'USDC', label: 'USDT/USDC', market: 'spot' },
    { symbol: 'TUSDUSDT', base: 'TUSD', quote: 'USDT', label: 'TUSD/USDT', market: 'spot' },
    { symbol: 'USDT.TUSD', base: 'USDT', quote: 'TUSD', label: 'USDT/TUSD', market: 'spot' },
    { symbol: 'USDPUSDT', base: 'USDP', quote: 'USDT', label: 'USDP/USDT', market: 'spot' },
    { symbol: 'USDT.USDP', base: 'USDT', quote: 'USDP', label: 'USDT/USDP', market: 'spot' },
    // Futures pairs (USDS-M)
    { symbol: 'BTCUSDT_PERP', base: 'BTC', quote: 'USDT', label: 'BTC/USDT:USDT', market: 'futuresUsds' },
    { symbol: 'ETHUSDT_PERP', base: 'ETH', quote: 'USDT', label: 'ETH/USDT:USDT', market: 'futuresUsds' },
    { symbol: 'BNBUSDT_PERP', base: 'BNB', quote: 'USDT', label: 'BNB/USDT:USDT', market: 'futuresUsds' },
    { symbol: 'SOLUSDT_PERP', base: 'SOL', quote: 'USDT', label: 'SOL/USDT:USDT', market: 'futuresUsds' },
    // Futures pairs (COIN-M)
    { symbol: 'BTCUSD_PERP', base: 'BTC', quote: 'USD', label: 'BTC/USD:USD', market: 'futuresCoin' },
    { symbol: 'ETHUSD_PERP', base: 'ETH', quote: 'USD', label: 'ETH/USD:USD', market: 'futuresCoin' },
    { symbol: 'BNBUSD_PERP', base: 'BNB', quote: 'USD', label: 'BNB/USD:USD', market: 'futuresCoin' },
    { symbol: 'SOLUSD_PERP', base: 'SOL', quote: 'USD', label: 'SOL/USD:USD', market: 'futuresCoin' },
  ],

  // Markets Binance does NOT offer directly
  unsupportedMarkets: ['gold', 'forex', 'commodities', 'real-estate'],

  // Audit logging
  audit: {
    enabled: true,
    logFile: './logs/audit.log',
    maxFileSizeMb: 10,
  },

  // Realtime sync interval (ms) for balance polling
  syncIntervalMs: 30000,

  // AI Agent configuration
  agentic: {
    enabled: true,
    selfLearning: true,
    autoDecisionMaking: true,
    profitablePriority: true,
    realtimeSync: true,
    webSearch: true,
    skills: true,
    plugins: true,
    tools: true,
    externalAccess: true,
  },

  // AI Agent earning methods
  earningMethods: [
    'auto_stake',
    'auto_subscribe',
    'earn_rewards',
    'task_rewards',
    'bot_trading',
    'arbitrage',
    'market_making',
    'copy_trading',
    'referral',
    'task_completion',
  ],

  // Supported AI agent frameworks
  agentFrameworks: ['OpenClaw', 'LangChain', 'CrewAI', 'Binance Agent OS', 'MCP Server'],
};

// Derive the active REST base URL from the mode. Defaults to testnet, so a
// missing/typo'd BINANCE_MODE can never route orders to production.
config.binance.baseUrl = config.mode === 'live'
  ? config.binance.liveBaseUrl
  : config.binance.testnetBaseUrl;

module.exports = config;