#!/usr/bin/env node
/**
 * Binance Trading Integration — HTTP Server
 * 
 * Wraps the CLI as an HTTP server for deployment to hoopstreet.space.
 * Provides REST endpoints for all trading operations.
 */

const http = require('http');
const BinanceTradingIntegration = require('./core/index');

const PORT = process.env.PORT || 3000;
const HOST = process.env.HOST || '0.0.0.0';

let integration = null;

async function startServer() {
  // Initialize integration with credentials from environment
  if (!process.env.BINANCE_API_KEY || !process.env.BINANCE_API_SECRET) {
    console.error('ERROR: BINANCE_API_KEY and BINANCE_API_SECRET environment variables are required');
    process.exit(1);
  }

  integration = new BinanceTradingIntegration({
    mode: process.env.BINANCE_MODE || 'live',
    apiKey: process.env.BINANCE_API_KEY,
    apiSecret: process.env.BINANCE_API_SECRET,
  });

  await integration.initialize();
  integration.startServices();

  console.log('Binance Trading Integration server started');
  console.log('Mode:', integration.mode);
  console.log('Testnet:', integration.binance.isTestnet());
  console.log('Listening on', HOST + ':' + PORT);
}

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');

  if (req.method === 'OPTIONS') {
    res.writeHead(204);
    res.end();
    return;
  }

  const url = new URL(req.url, `http://${req.headers.host}`);
  const pathname = url.pathname;
  const method = req.method;

  try {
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
      // Not implemented in simple handler - use CLI instead
      res.writeHead(501);
      res.end(JSON.stringify({ error: 'Use CLI for feature toggles' }));
      return;
    }

    // Place order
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

server.listen(PORT, HOST, () => {
  console.log('Server listening on http://' + HOST + ':' + PORT);
});

// Start initialization
startServer().catch((err) => {
  console.error('Failed to start server:', err.message);
  process.exit(1);
});

// Graceful shutdown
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