#!/usr/bin/env node
/**
 * Binance Trading Integration — CLI
 * 
 * Commands:
 *   status          Show full system status
 *   balances        Fetch realtime Binance balances
 *   limits          Show trade limits and current usage
 *   features        Show all feature toggle states
 *   toggle <name> <on|off>  Enable/disable a feature
 *   set-limit <key> <value> Update a trade limit
 *   order <symbol> <side> <type> [qtyUsdt] [qty] [price]  Place spot order
 *   cancel <symbol> <orderId>  Cancel an open order
 *   order-status <symbol> <orderId>  Get order status
 *   open-orders [symbol]  Get open orders
 *   earn-perms      Check Binance earn/staking permissions
 *   init            Initialize and verify Binance connection
 *   audit [limit]   Show recent audit log entries
 *   dashboard       Show dashboard HTML file path
 */

const BinanceTradingIntegration = require('./core/index');

function printHelp() {
  console.log('Binance Trading CLI — Commands:');
  console.log('  status          Show full system status');
  console.log('  balances        Fetch realtime Binance balances');
  console.log('  limits          Show trade limits and current usage');
  console.log('  features        Show all feature toggle states');
  console.log('  toggle <name> <on|off>  Enable/disable a feature');
  console.log('  set-limit <key> <value> Update a trade limit');
  console.log('  order <symbol> <side> <type> [qtyUsdt] [qty] [price]  Place spot order');
  console.log('  cancel <symbol> <orderId>  Cancel an open order');
  console.log('  order-status <symbol> <orderId>  Get order status');
  console.log('  open-orders [symbol]  Get open orders');
  console.log('  earn-perms      Check Binance earn/staking permissions');
  console.log('  init            Initialize and verify Binance connection');
  console.log('  audit [limit]   Show recent audit log entries');
  console.log('  dashboard       Show dashboard HTML file path');
  console.log('');
  console.log('Set BINANCE_API_KEY and BINANCE_API_SECRET env vars.');
  console.log('Set BINANCE_MODE=live for live trading (testnet default).');
}

async function main() {
  const command = process.argv[2];

  // Show help without requiring credentials
  if (!command || command === '--help' || command === '-h') {
    printHelp();
    return;
  }

  const integration = new BinanceTradingIntegration({
    mode: process.env.BINANCE_MODE || 'testnet',
    apiKey: process.env.BINANCE_API_KEY,
    apiSecret: process.env.BINANCE_API_SECRET,
  });

  try {
    await integration.initialize();

    switch (command) {
      case 'status': {
        const status = await integration.getStatus();
        console.log(JSON.stringify(status, null, 2));
        break;
      }
      case 'balances': {
        const balances = await integration.balanceSync.fetchOnce();
        console.log(JSON.stringify(balances, null, 2));
        break;
      }
      case 'limits': {
        console.log(JSON.stringify(integration.tradeLimits.getStatus(), null, 2));
        break;
      }
      case 'features': {
        console.log(JSON.stringify(integration.featureToggle.getAllStates(), null, 2));
        break;
      }
      case 'toggle': {
        const name = process.argv[3];
        const on = process.argv[4];
        if (!name) {
          console.error('Usage: node src/cli.js toggle <featureName> <on|off>');
          process.exit(1);
        }
        const requested = on === 'on' || on === '1' || on === 'true';
        const result = await integration.setFeature(name, requested);
        console.log(JSON.stringify(result, null, 2));
        break;
      }
      case 'set-limit': {
        const key = process.argv[3];
        const value = process.argv[4];
        if (!key || !value) {
          console.error('Usage: node src/cli.js set-limit <key> <value>');
          process.exit(1);
        }
        try {
          const result = integration.tradeLimits.updateLimit(key, value);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'order': {
        const symbol = process.argv[3];
        const side = process.argv[4];
        const type = process.argv[5];
        const quantityUsdt = process.argv[6];
        const quantity = process.argv[7];
        const price = process.argv[8];

        if (!symbol || !side || !type) {
          console.error('Usage: node src/cli.js order <symbol> <side> <type> [quantityUsdt] [quantity] [price]');
          console.error('Example: node src/cli.js order BTC/USDT BUY MARKET 100');
          console.error('Example: node src/cli.js order BTC/USDT SELL LIMIT 0.001 60000');
          process.exit(1);
        }

        const params = { symbol, side, type };
        if (quantityUsdt) params.quantityUsdt = quantityUsdt;
        if (quantity) params.quantity = quantity;
        if (price) params.price = price;

        try {
          const result = await integration.orderService.placeOrder(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Order error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'cancel': {
        const symbol = process.argv[3];
        const orderId = process.argv[4];
        if (!symbol || !orderId) {
          console.error('Usage: node src/cli.js cancel <symbol> <orderId>');
          process.exit(1);
        }
        try {
          const result = await integration.orderService.cancelOrder(symbol, orderId);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Cancel error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'order-status': {
        const symbol = process.argv[3];
        const orderId = process.argv[4];
        if (!symbol || !orderId) {
          console.error('Usage: node src/cli.js order-status <symbol> <orderId>');
          process.exit(1);
        }
        try {
          const result = await integration.orderService.getOrderStatus(symbol, orderId);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Order status error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'open-orders': {
        const symbol = process.argv[3];
        try {
          const result = await integration.orderService.getOpenOrders(symbol);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Open orders error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'earn-perms': {
        try {
          const perms = await integration.earnService.checkPermissions();
          console.log(JSON.stringify(perms, null, 2));
        } catch (err) {
          console.error('Earn permissions error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'init': {
        console.log(`Integration initialized. Mode: ${integration.mode}`);
        console.log(`Testnet: ${integration.binance.isTestnet()}`);
        console.log(`Base URL: ${integration.binance.baseUrl}`);
        console.log('Withdrawal: DISABLED');
        break;
      }
      case 'audit': {
        const limit = parseInt(process.argv[3]) || 50;
        const entries = integration.getAuditLog(limit);
        console.log(JSON.stringify(entries, null, 2));
        break;
      }
      case 'dashboard': {
        const path = require('path');
        const dashboardPath = path.resolve(__dirname, 'ui', 'dashboard.html');
        console.log(dashboardPath);
        break;
      }
      case 'dashboard-file': {
        const path = require('path');
        const dashboardPath = path.resolve(__dirname, 'ui', 'dashboard.html');
        console.log(dashboardPath);
        break;
      }
      default:
        printHelp();
        process.exit(1);
    }

    integration.stopServices();
  } catch (err) {
    console.error('Error:', err.message);
    integration.stopServices();
    process.exit(1);
  }
}

main();