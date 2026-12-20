#!/usr/bin/env node
/**
 * Binance Trading Integration — HTTP Server (Professional Edition)
 * 
 * Wraps the CLI as an HTTP server for deployment to hoopstreet.space.
 * Provides REST endpoints for ALL trading operations across all markets.
 */

const http = require('http');
const BinanceTradingIntegration = require('./core/index');

const PORT = process.env.PORT || 3000;
const HOST = process.env.HOST || '0.0.0.0';

// Trusted IP whitelist — only these IPs may access the API.
// Populate TRUSTED_IPS env var as comma-separated list for deployment.
// Defaults to the 5 approved IPs below.
const TRUSTED_IPS = (process.env.TRUSTED_IPS || '49.145.169.147,100.105.31.85,100.104.74.114,67.213.112.7,208.77.246.134')
  .split(',')
  .map(ip => ip.trim())
  .filter(Boolean);

let integration = null;

async function startServer() {
  if (!process.env.BINANCE_API_KEY || !process.env.BINANCE_API_SECRET) {
    console.error('ERROR: BINANCE_API_KEY and BINANCE_API_SECRET environment variables are required');
    process.exit(1);
  }

  integration = new BinanceTradingIntegration({
    // Default to testnet. Live mode must be opted into explicitly via
    // BINANCE_MODE=live; never default to real-money trading.
    mode: process.env.BINANCE_MODE || 'testnet',
    apiKey: process.env.BINANCE_API_KEY,
    apiSecret: process.env.BINANCE_API_SECRET,
  });

  await integration.initialize();
  integration.startServices();

  console.log('Binance Trading Integration server started');
  console.log('Mode:', integration.mode);
  console.log('Testnet:', integration.binance.isTestnet());

  // Only start accepting connections after initialization is complete.
  server.listen(PORT, HOST, () => {
    console.log('Server listening on http://' + HOST + ':' + PORT);
  });
}

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS, DELETE');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');

  // IP whitelist enforcement
  const forwarded = req.headers['x-forwarded-for'];
  const realIp = req.headers['x-real-ip'];
  const socketIp = req.socket && req.socket.remoteAddress ? req.socket.remoteAddress.replace(/^::ffff:/, '') : null;
  const clientIp = (forwarded ? forwarded.split(',')[0].trim() : null) || realIp || socketIp || '';

  if (clientIp && !TRUSTED_IPS.includes(clientIp)) {
    res.writeHead(403, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ error: 'Forbidden: IP not whitelisted', code: 'IP_NOT_WHITELISTED', ip: clientIp }));
    return;
  }

  if (req.method === 'OPTIONS') {
    res.writeHead(204);
    res.end();
    return;
  }

  const url = new URL(req.url, `http://${req.headers.host}`);
  const pathname = url.pathname;
  const method = req.method;

  try {
    // Guard: refuse requests until initialization completes
    if (!integration) {
      res.writeHead(503, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: 'Service initializing', code: 'INITIALIZING' }));
      return;
    }

    // Serve the dashboard HTML at the root path (single-origin deploy).
    if (pathname === '/' && method === 'GET') {
      res.writeHead(200, { 'Content-Type': 'text/html' });
      res.end(require('fs').readFileSync(require('path').join(__dirname, '..', 'public', 'index.html'), 'utf8'));
      return;
    }

    // Health check
    if (pathname === '/health' && method === 'GET') {
      res.writeHead(200);
      res.end(JSON.stringify({
        status: 'healthy',
        mode: integration.mode,
        testnet: integration.binance.isTestnet(),
        initialized: integration._initialized,
        timestamp: new Date().toISOString(),
      }));
      return;
    }

    // System status
    if (pathname === '/status' && method === 'GET') {
      const status = await integration.getStatus();
      res.writeHead(200);
      res.end(JSON.stringify(status));
      return;
    }

    // Balances
    if (pathname === '/balances' && method === 'GET') {
      const balances = await integration.balanceSync.fetchOnce();
      res.writeHead(200);
      res.end(JSON.stringify(balances));
      return;
    }

    // Trade limits
    if (pathname === '/limits' && method === 'GET') {
      res.writeHead(200);
      res.end(JSON.stringify(integration.tradeLimits.getStatus()));
      return;
    }

    // Features
    if (pathname === '/features' && method === 'GET') {
      res.writeHead(200);
      res.end(JSON.stringify(integration.featureToggle.getAllStates()));
      return;
    }

    // Toggle feature
    if (pathname === '/features/:name' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.setFeature(params.name, params.requested);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Spot order
    if (pathname === '/order' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.orderService.placeOrder(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Cancel order
    if (pathname === '/order/cancel' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const { symbol, orderId } = JSON.parse(body);
      const result = await integration.orderService.cancelOrder(symbol, orderId);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Order status
    if (pathname === '/order/status' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const { symbol, orderId } = JSON.parse(body);
      const result = await integration.orderService.getOrderStatus(symbol, orderId);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Futures order
    if (pathname === '/futures/order' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.futuresService.placeFuturesOrder(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Options order
    if (pathname === '/options/order' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.optionsService.placeOptionsOrder(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Margin order
    if (pathname === '/margin/order' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.marginService.placeMarginOrder(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Portfolio margin order
    if (pathname === '/portfolio-margin/order' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.portfolioMarginService.placePortfolioMarginOrder(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Algo order
    if (pathname === '/algo/order' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.algoTradingService.createAlgoOrder(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Copy trader
    if (pathname === '/copy/trader' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.copyTradingService.copyTrader(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Stake
    if (pathname === '/stake' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.stakingService.stakeAsset(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Subscribe earn
    if (pathname === '/earn/subscribe' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.simpleEarnService.subscribeProduct(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Borrow crypto
    if (pathname === '/loan/borrow' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.cryptoLoanService.borrowCrypto(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // VIP loan
    if (pathname === '/vip-loan/borrow' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.vipLoanService.borrowVipLoan(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Pay
    if (pathname === '/pay' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.binancePayService.createPayment(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Connect Web3
    if (pathname === '/web3/connect' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.web3Service.connectWallet(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Register DApp
    if (pathname === '/web3/dapp' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.web3Service.registerDApp(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Create agent wallet
    if (pathname === '/agentic/wallet' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.agenticWalletService.createAgentWallet(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Create agent session
    if (pathname === '/agentic/session' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.agenticWalletService.createAgentSession(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Prediction
    if (pathname === '/prediction' && method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const params = JSON.parse(body);
      const result = await integration.predictionService.placePrediction(params);
      res.writeHead(200);
      res.end(JSON.stringify(result));
      return;
    }

    // Audit log
    if (pathname === '/audit' && method === 'GET') {
      const limit = parseInt(url.searchParams.get('limit')) || 50;
      const entries = integration.getAuditLog(limit);
      res.writeHead(200);
      res.end(JSON.stringify(entries));
      return;
    }

    // Earn permissions
    if (pathname === '/earn/perms' && method === 'GET') {
      const perms = await integration.earnService.checkPermissions();
      res.writeHead(200);
      res.end(JSON.stringify(perms));
      return;
    }

    // 404
    res.writeHead(404);
    res.end(JSON.stringify({ error: 'Not found' }));
  } catch (err) {
    console.error('Request error:', err.message);
    res.writeHead(500);
    res.end(JSON.stringify({ error: err.message }));
  }
});

startServer().catch((err) => {
  console.error('Failed to start server:', err.message);
  process.exit(1);
});

process.on('SIGTERM', () => {
  console.log('SIGTERM received, shutting down...');
  integration.stopServices();
  server.close(() => {
    console.log('Server closed');
    process.exit(0);
  });
});

process.on('SIGINT', () => {
  console.log('SIGINT received, shutting down...');
  integration.stopServices();
  server.close(() => {
    console.log('Server closed');
    process.exit(0);
  });
});