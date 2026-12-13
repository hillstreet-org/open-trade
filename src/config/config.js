/**
 * Binance Trading Integration - Configuration
 * 
 * All credentials use SecretRefs (${secret:NAME}) — never hardcoded values.
 * Withdrawal is explicitly DISABLED and will not be enabled.
 * 
 * Mode: testnet/sandbox by default. Live trading requires explicit user
 * confirmation AND verified Binance API permissions.
 */

const config = {
  // Binance API credentials (stored in OpenClaw secret store, not here)
  binance: {
    apiKeyRef: '${secret:BINANCE_API_KEY}',
    apiSecretRef: '${secret:BINANCE_API_SECRET}',
    // Testnet base URL — sandbox only. Switch to production only after
    // testnet validation AND explicit user approval for live funds.
    baseUrl: 'https://testnet.binance.vision',
    websocketUrl: 'wss://testnet.binance.vision/ws',
    // REST API rate limits (Binance defaults)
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

  // Feature toggles. Each feature has:
  //  - requested: what the user asked for (UI setting)
  //  - active: whether the backend has it actually enabled (depends on Binance permissions)
  features: {
    botTrading: { requested: false, active: false },
    autoStake: { requested: false, active: false },
    autoSubscribe: { requested: false, active: false },
    earnRewards: { requested: false, active: false },
    taskRewards: { requested: false, active: false },
    realtimeBalanceSync: { requested: false, active: false },
    coinConversion: { requested: false, active: false },
    realtimeDataVisuals: { requested: false, active: false },
  },

  // Backend-enforced trade limits. These are enforced in code, not just UI.
  // Values are placeholders — user must set appropriate limits for their account.
  tradeLimits: {
    maxPositionSizeUsdt: 1000,        // max USDT per single trade
    maxDailyLossUsdt: 500,            // max USDT loss per day
    maxOpenOrders: 10,                // max simultaneous open orders
    minOrderSizeUsdt: 10,             // min USDT per trade
    maxSlippagePercent: 1.0,          // max allowed slippage %
    allowedPairs: [
      // Major two-way pairs
      'BTC/USDT', 'USDT/BTC', 'ETH/USDT', 'USDT/ETH', 'BNB/USDT', 'USDT/BNB',
      'SOL/USDT', 'USDT/SOL', 'ADA/USDT', 'USDT/ADA', 'XRP/USDT', 'USDT/XRP',
      'DOGE/USDT', 'USDT/DOGE', 'TRX/USDT', 'USDT/TRX', 'TON/USDT', 'USDT/TON',
      'DOT/USDT', 'USDT/DOT', 'LINK/USDT', 'USDT/LINK', 'MATIC/USDT', 'USDT/MATIC',
      // BTC pairs (two-way)
      'ETH/BTC', 'BTC/ETH', 'BNB/BTC', 'BTC/BNB', 'SOL/BTC', 'BTC/SOL',
      'ADA/BTC', 'BTC/ADA', 'XRP/BTC', 'BTC/XRP', 'DOGE/BTC', 'BTC/DOGE',
      // BNB pairs
      'BNB/ETH', 'ETH/BNB', 'SOL/BNB', 'BNB/SOL', 'ADA/BNB', 'BNB/ADA',
      // USDC pairs (two-way)
      'BTC/USDC', 'USDC/BTC', 'ETH/USDC', 'USDC/ETH', 'BNB/USDC', 'USDC/BNB',
      'SOL/USDC', 'USDC/SOL', 'ADA/USDC', 'USDC/ADA', 'XRP/USDC', 'USDC/XRP',
      // EUR pairs
      'BTC/EUR', 'EUR/BTC', 'ETH/EUR', 'EUR/ETH', 'BNB/EUR', 'EUR/BNB',
      // USD1 pairs
      'BTC/USD1', 'USD1/BTC', 'ETH/USD1', 'USD1/ETH', 'BNB/USD1', 'USD1/BNB',
      // USD pairs
      'BTC/USD', 'USD/BTC', 'ETH/USD', 'USD/ETH', 'BNB/USD', 'USD/BNB',
      // Cross pairs
      'SOL/ETH', 'ETH/SOL', 'POL/BNB', 'BNB/POL',
      // Stablecoin pairs
      'USDC/USDT', 'USDT/USDC', 'USDT/USD', 'USD/USDT', 'USDC/USD', 'USD/USDC',
    ],
  },

  // Supported conversion pairs (Binance spot symbols) — two-way for all major coins
  conversionPairs: [
    // BTC two-way
    { symbol: 'BTCUSDT', base: 'BTC', quote: 'USDT', label: 'BTC/USDT' },
    { symbol: 'USDTBTC', base: 'USDT', quote: 'BTC', label: 'USDT/BTC' },
    { symbol: 'BTCEUR', base: 'BTC', quote: 'EUR', label: 'BTC/EUR' },
    { symbol: 'EURBTC', base: 'EUR', quote: 'BTC', label: 'EUR/BTC' },
    { symbol: 'BTCUSD', base: 'BTC', quote: 'USD', label: 'BTC/USD' },
    { symbol: 'USDBTC', base: 'USD', quote: 'BTC', label: 'USD/BTC' },
    { symbol: 'BTCBUSD', base: 'BTC', quote: 'BUSD', label: 'BTC/BUSD' },
    { symbol: 'BUSDBTC', base: 'BUSD', quote: 'BTC', label: 'BUSD/BTC' },
    // ETH two-way
    { symbol: 'ETHUSDT', base: 'ETH', quote: 'USDT', label: 'ETH/USDT' },
    { symbol: 'USDTETH', base: 'USDT', quote: 'ETH', label: 'USDT/ETH' },
    { symbol: 'ETHEUR', base: 'ETH', quote: 'EUR', label: 'ETH/EUR' },
    { symbol: 'EURETH', base: 'EUR', quote: 'ETH', label: 'EUR/ETH' },
    { symbol: 'ETHUSD', base: 'ETH', quote: 'USD', label: 'ETH/USD' },
    { symbol: 'USDETH', base: 'USD', quote: 'ETH', label: 'USD/ETH' },
    // BNB two-way
    { symbol: 'BNBUSDT', base: 'BNB', quote: 'USDT', label: 'BNB/USDT' },
    { symbol: 'USDTBNB', base: 'USDT', quote: 'BNB', label: 'USDT/BNB' },
    { symbol: 'BNBEUR', base: 'BNB', quote: 'EUR', label: 'BNB/EUR' },
    { symbol: 'EURBNB', base: 'EUR', quote: 'BNB', label: 'EUR/BNB' },
    { symbol: 'BNBUSD', base: 'BNB', quote: 'USD', label: 'BNB/USD' },
    { symbol: 'USDBNB', base: 'USD', quote: 'BNB', label: 'USD/BNB' },
    // SOL two-way
    { symbol: 'SOLUSDT', base: 'SOL', quote: 'USDT', label: 'SOL/USDT' },
    { symbol: 'USDTSOL', base: 'USDT', quote: 'SOL', label: 'USDT/SOL' },
    { symbol: 'SOLEUR', base: 'SOL', quote: 'EUR', label: 'SOL/EUR' },
    { symbol: 'EURSOL', base: 'EUR', quote: 'SOL', label: 'EUR/SOL' },
    { symbol: 'SOLUSD', base: 'SOL', quote: 'USD', label: 'SOL/USD' },
    { symbol: 'USDSOL', base: 'USD', quote: 'SOL', label: 'USD/SOL' },
    // ADA two-way
    { symbol: 'ADAUSDT', base: 'ADA', quote: 'USDT', label: 'ADA/USDT' },
    { symbol: 'USDTADA', base: 'USDT', quote: 'ADA', label: 'USDT/ADA' },
    { symbol: 'ADAEUR', base: 'ADA', quote: 'EUR', label: 'ADA/EUR' },
    { symbol: 'EURADA', base: 'EUR', quote: 'ADA', label: 'EUR/ADA' },
    // XRP two-way
    { symbol: 'XRPUSDT', base: 'XRP', quote: 'USDT', label: 'XRP/USDT' },
    { symbol: 'USDTXRP', base: 'USDT', quote: 'XRP', label: 'USDT/XRP' },
    { symbol: 'XRPEUR', base: 'XRP', quote: 'EUR', label: 'XRP/EUR' },
    { symbol: 'EURXRP', base: 'EUR', quote: 'XRP', label: 'EUR/XRP' },
    // DOGE two-way
    { symbol: 'DOGEUSDT', base: 'DOGE', quote: 'USDT', label: 'DOGE/USDT' },
    { symbol: 'USDTDOGE', base: 'USDT', quote: 'DOGE', label: 'USDT/DOGE' },
    // TRX two-way
    { symbol: 'TRXUSDT', base: 'TRX', quote: 'USDT', label: 'TRX/USDT' },
    { symbol: 'USDTTRX', base: 'USDT', quote: 'TRX', label: 'USDT/TRX' },
    // TON two-way
    { symbol: 'TONUSDT', base: 'TON', quote: 'USDT', label: 'TON/USDT' },
    { symbol: 'USDTTOM', base: 'USDT', quote: 'TON', label: 'USDT/TON' },
    // DOT two-way
    { symbol: 'DOTUSDT', base: 'DOT', quote: 'USDT', label: 'DOT/USDT' },
    { symbol: 'USDT.DOT', base: 'USDT', quote: 'DOT', label: 'USDT/DOT' },
    // LINK two-way
    { symbol: 'LINKUSDT', base: 'LINK', quote: 'USDT', label: 'LINK/USDT' },
    { symbol: 'USDT.LINK', base: 'USDT', quote: 'LINK', label: 'USDT/LINK' },
    // MATIC two-way
    { symbol: 'MATICUSDT', base: 'MATIC', quote: 'USDT', label: 'MATIC/USDT' },
    { symbol: 'USDT.MATIC', base: 'USDT', quote: 'MATIC', label: 'USDT/MATIC' },
    // BTC pairs (two-way)
    { symbol: 'ETHBTC', base: 'ETH', quote: 'BTC', label: 'ETH/BTC' },
    { symbol: 'BTCETH', base: 'BTC', quote: 'ETH', label: 'BTC/ETH' },
    { symbol: 'BNBBTC', base: 'BNB', quote: 'BTC', label: 'BNB/BTC' },
    { symbol: 'BTCBNB', base: 'BTC', quote: 'BNB', label: 'BTC/BNB' },
    { symbol: 'SOLBTC', base: 'SOL', quote: 'BTC', label: 'SOL/BTC' },
    { symbol: 'BTCSOL', base: 'BTC', quote: 'SOL', label: 'BTC/SOL' },
    { symbol: 'ADABTC', base: 'ADA', quote: 'BTC', label: 'ADA/BTC' },
    { symbol: 'BTCADA', base: 'BTC', quote: 'ADA', label: 'BTC/ADA' },
    { symbol: 'XRPBTC', base: 'XRP', quote: 'BTC', label: 'XRP/BTC' },
    { symbol: 'BTCXRP', base: 'BTC', quote: 'XRP', label: 'BTC/XRP' },
    { symbol: 'DOGEBTC', base: 'DOGE', quote: 'BTC', label: 'DOGE/BTC' },
    { symbol: 'BTCDOGE', base: 'BTC', quote: 'DOGE', label: 'BTC/DOGE' },
    // USDC pairs (two-way)
    { symbol: 'BTCUSDC', base: 'BTC', quote: 'USDC', label: 'BTC/USDC' },
    { symbol: 'USDCBTC', base: 'USDC', quote: 'BTC', label: 'USDC/BTC' },
    { symbol: 'ETHUSDC', base: 'ETH', quote: 'USDC', label: 'ETH/USDC' },
    { symbol: 'USDCETH', base: 'USDC', quote: 'ETH', label: 'USDC/ETH' },
    { symbol: 'BNBUSDC', base: 'BNB', quote: 'USDC', label: 'BNB/USDC' },
    { symbol: 'USDCBNB', base: 'USDC', quote: 'BNB', label: 'USDC/BNB' },
    { symbol: 'SOLUSDC', base: 'SOL', quote: 'USDC', label: 'SOL/USDC' },
    { symbol: 'USDCSOL', base: 'USDC', quote: 'SOL', label: 'USDC/SOL' },
    { symbol: 'ADAUSDC', base: 'ADA', quote: 'USDC', label: 'ADA/USDC' },
    { symbol: 'USDCADA', base: 'USDC', quote: 'ADA', label: 'USDC/ADA' },
    { symbol: 'XRPUSDC', base: 'XRP', quote: 'USDC', label: 'XRP/USDC' },
    { symbol: 'USDCXRP', base: 'USDC', quote: 'XRP', label: 'USDC/XRP' },
    // Stablecoin pairs (two-way)
    { symbol: 'USDCUSDT', base: 'USDC', quote: 'USDT', label: 'USDC/USDT' },
    { symbol: 'USDTUSDC', base: 'USDT', quote: 'USDC', label: 'USDT/USDC' },
    { symbol: 'TUSDUSDT', base: 'TUSD', quote: 'USDT', label: 'TUSD/USDT' },
    { symbol: 'USDT.TUSD', base: 'USDT', quote: 'TUSD', label: 'USDT/TUSD' },
    { symbol: 'USDPUSDT', base: 'USDP', quote: 'USDT', label: 'USDP/USDT' },
    { symbol: 'USDT.USDP', base: 'USDT', quote: 'USDP', label: 'USDT/USDP' },
  ],

  // Markets Binance does NOT offer directly (gold, forex require separate data sources)
  unsupportedMarkets: ['gold', 'forex', 'commodities'],

  // Audit logging
  audit: {
    enabled: true,
    logFile: './logs/audit.log',
    maxFileSizeMb: 10,
  },

  // Realtime sync interval (ms) for balance polling
  syncIntervalMs: 30000,
};

module.exports = config;