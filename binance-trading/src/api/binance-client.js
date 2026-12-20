/**
 * Binance API Client — Testnet/Sandbox Only
 * 
 * Connects to Binance Testnet (https://testnet.binance.vision/api).
 * Does NOT connect to production Binance by default.
 * 
 * Withdrawal is explicitly NOT supported — no withdrawal endpoints are called.
 * 
 * Credentials are loaded via SecretRefs (${secret:BINANCE_API_KEY},
 * ${secret:BINANCE_API_SECRET}) and resolved by the calling service layer.
 */

const crypto = require('crypto');
const https = require('https');
const { URL } = require('url');

class BinanceClient {
  constructor({ apiKey, apiSecret, baseUrl = 'https://testnet.binance.vision/api', recvWindow = 5000 }) {
    this.apiKey = apiKey;
    this.apiSecret = apiSecret;
    this.baseUrl = baseUrl;
    this.recvWindow = recvWindow;
    this._isTestnet = baseUrl.includes('testnet');

    if (!this._isTestnet) {
      console.warn('[BinanceClient] WARNING: Connecting to NON-testnet Binance URL. '
        + 'Ensure this is intentional and live trading is explicitly approved.');
    }
  }

  /**
   * Generate HMAC-SHA256 signature for signed endpoints.
   */
  _sign(queryString) {
    return crypto.createHmac('sha256', this.apiSecret).update(queryString).digest('hex');
  }

  /**
   * Build query string from params object.
   */
  _buildQuery(params) {
    return Object.entries(params)
      .filter(([, v]) => v !== undefined && v !== null)
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
      .join('&');
  }

  /**
   * Make a REST API request to Binance.
   * @param {string} method - HTTP method
   * @param {string} endpoint - API endpoint path
   * @param {object} params - query/body parameters
   * @param {boolean} signed - whether the endpoint requires HMAC signature
   */
  async request(method, endpoint, params = {}, signed = false) {
    const query = this._buildQuery(params);
    const url = new URL(`${this.baseUrl}${endpoint}`);

    const headers = {
      'Content-Type': 'application/json',
      'X-MBX-APIKEY': this.apiKey,
    };

    let finalQuery = query;
    if (signed) {
      const timestamp = Date.now();
      const signedQuery = query ? `${query}&timestamp=${timestamp}&recvWindow=${this.recvWindow}`
        : `timestamp=${timestamp}&recvWindow=${this.recvWindow}`;
      const signature = this._sign(signedQuery);
      finalQuery = `${signedQuery}&signature=${signature}`;
    }

    const fullUrl = finalQuery ? `${url.toString()}?${finalQuery}` : url.toString();

    return new Promise((resolve, reject) => {
      const reqOptions = {
        hostname: url.hostname,
        port: url.port || 443,
        path: url.pathname + (finalQuery ? `?${finalQuery}` : ''),
        method,
        headers,
        timeout: 15000,
      };

      const req = https.request(reqOptions, (res) => {
        let data = '';
        res.on('data', chunk => data += chunk);
        res.on('end', () => {
          try {
            const parsed = data ? JSON.parse(data) : {};
            if (res.statusCode >= 400) {
              reject(new Error(`Binance API error ${res.statusCode}: ${JSON.stringify(parsed)}`));
            } else {
              resolve(parsed);
            }
          } catch (e) {
            reject(new Error(`Failed to parse Binance response: ${data}`));
          }
        });
      });

      req.on('error', (e) => reject(new Error(`Binance request failed: ${e.message}`)));
      req.on('timeout', () => { req.destroy(); reject(new Error('Binance request timed out')); });

      req.end();
    });
  }

  /**
   * Test connectivity to Binance.
   */
  async ping() {
    return this.request('GET', '/api/v3/ping');
  }

  /**
   * Get server time.
   */
  async serverTime() {
    return this.request('GET', '/api/v3/time');
  }

  /**
   * Get account information (requires signed endpoint).
   * Returns balances and permissions.
   */
  async getAccount() {
    return this.request('GET', '/api/v3/account', {}, true);
  }

  /**
   * Get balance for a specific asset.
   */
  async getBalance(asset) {
    const account = await this.getAccount();
    const balance = account.balances.find(b => b.asset === asset);
    if (!balance) return { asset, free: '0', locked: '0' };
    return balance;
  }

  /**
   * Get all balances.
   */
  async getAllBalances() {
    const account = await this.getAccount();
    return account.balances.filter(b => parseFloat(b.free) > 0 || parseFloat(b.locked) > 0);
  }

  /**
   * Get symbol price ticker.
   */
  async getPrice(symbol) {
    return this.request('GET', '/api/v3/ticker/price', { symbol });
  }

  /**
   * Get 24hr ticker price change statistics.
   */
  async getTicker24hr(symbol) {
    return this.request('GET', '/api/v3/ticker/24hr', { symbol });
  }

  /**
   * Get candlestick/Kline data for charting.
   * @param {string} symbol - e.g. BTCUSDT
   * @param {string} interval - e.g. 1m, 5m, 15m, 1h, 4h, 1d
   * @param {number} limit - number of candles (default 100, max 1000)
   */
  async getKlines(symbol, interval = '1m', limit = 100) {
    return this.request('GET', '/api/v3/klines', { symbol, interval, limit });
  }

  /**
   * Place a new order (requires signed endpoint).
   * Supported types: MARKET, LIMIT. Withdrawal is NOT supported.
   * @param {object} params - { symbol, side, type, quantity, price?, timeInForce? }
   */
  async placeOrder(params) {
    const required = ['symbol', 'side', 'type', 'quantity'];
    for (const r of required) {
      if (!(r in params)) {
        throw new Error(`Missing required parameter: ${r}`);
      }
    }

    // Explicitly reject any withdrawal-like parameters
    if (params.withdraw || params.withdrawal) {
      throw new Error('Withdrawal is not supported by this integration');
    }

    return this.request('POST', '/api/v3/order', params, true);
  }

  /**
   * Cancel an open order.
   */
  async cancelOrder(symbol, orderId) {
    return this.request('DELETE', '/api/v3/order', { symbol, orderId }, true);
  }

  /**
   * Get order status.
   */
  async getOrder(symbol, orderId) {
    return this.request('GET', '/api/v3/order', { symbol, orderId }, true);
  }

  /**
   * Get all open orders for a symbol.
   */
  async getOpenOrders(symbol) {
    return this.request('GET', '/api/v3/openOrders', { symbol }, true);
  }

  /**
   * Get recent trades for a symbol.
   */
  async getRecentTrades(symbol, limit = 50) {
    return this.request('GET', '/api/v3/recentTrades', { symbol, limit });
  }

  /**
   * Get exchange info (symbols, filters, permissions).
   */
  async getExchangeInfo() {
    return this.request('GET', '/api/v3/exchangeInfo');
  }

  /**
   * Check if this client is connected to testnet.
   */
  isTestnet() {
    return this._isTestnet;
  }
}

module.exports = BinanceClient;